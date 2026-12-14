from datetime import datetime, timezone
from typing import Annotated

from fastapi import (
    APIRouter,
    HTTPException,
    BackgroundTasks,
    Query,
    Depends,
    Request,
    UploadFile,
    Response,
)
from sqlalchemy.exc import IntegrityError

from src.accounts.avatars import (
    InvalidImageError,
    MAX_UPLOAD_MEGABYTES,
    MAX_UPLOAD_BYTES,
)
from src.accounts.dependencies import CurrentUserDep, AdminUserDep
from src.accounts.service import handle_avatar_upload, handle_avatar_delete
from src.core.pagination import PaginationDep
from src.core.rate_limit import (
    limiter,
    LOGIN_RATE_LIMIT,
    EMAIL_RATE_LIMIT,
    AVATAR_UPLOAD_RATE_LIMIT,
)
from src.core.schemas import ErrorResponseSchema, Page, MessageResponseSchema, Id
from src.core.config import get_settings
from src.core.mailer import EmailSenderDep
from src.accounts import crud
from src.accounts.models import UserGroupEnum
from src.accounts.schemas import (
    UserRegistrationResponseSchema,
    UserRegistrationRequestSchema,
    ResendActivationTokenRequestSchema,
    UserLoginRequestSchema,
    UserLoginResponseSchema,
    UserDetailResponseSchema,
    RefreshTokenRequestSchema,
    RefreshTokenResponseSchema,
    ChangePasswordRequestSchema,
    ForgotPasswordRequestSchema,
    ResetPasswordRequestSchema,
    ChangeGroupRequestSchema,
    UserQueryParameters,
    UserProfileDetailSchema,
    UserProfileUpdateSchema,
)
from src.core.security import (
    verify_hashed_password,
    create_access_token,
    decode_token,
    TokenTypeEnum,
    InvalidTokenError,
    hash_password,
    generate_token,
    hash_token,
)
from src.core.storage import ObjectStorageDep, StorageError, StorageNotFoundError
from src.database.session import DbDep

router = APIRouter()
settings = get_settings()


def generate_activation_link(token: str) -> str:
    return (
        f"{settings.BASE_URL}{settings.API_VERSION_PREFIX}"
        f"/accounts/activate?token={token}"
    )


@router.post(
    "/register",
    status_code=201,
    summary="Register a new user",
    responses={
        409: {"model": ErrorResponseSchema, "description": "Email already registered"},
        429: {
            "model": ErrorResponseSchema,
            "description": "Too many registration attempts. Try again later.",
        },
    },
)
@limiter.limit(EMAIL_RATE_LIMIT)
async def register_user(
    db: DbDep,
    request: Request,
    data: UserRegistrationRequestSchema,
    background_tasks: BackgroundTasks,
    email_sender: EmailSenderDep,
) -> UserRegistrationResponseSchema:
    """
    Create an inactive user account and send an activation link by email.

    The link is valid for 24 hours. If it expires, request a new one via
    `/resend-activation`.

    At most 3 registration attempts per minute and 10 per hour from the same IP address.
    Further attempts return 429 until the limit resets.
    """
    existing_user = await crud.get_user_by_email(db=db, email=data.email)
    if existing_user is not None:
        raise HTTPException(
            status_code=409, detail="A user with this email already exists"
        )
    user_group = await crud.get_user_group_by_name(db=db, name=UserGroupEnum.USER)
    if user_group is None:
        raise HTTPException(status_code=500, detail="Default user group not found")

    try:
        new_user = await crud.create_user(db=db, data=data, user_group=user_group)
        activation_token = await crud.create_activation_token(
            db=db, user_id=new_user.id
        )
        await db.commit()
    except IntegrityError:
        raise HTTPException(
            status_code=409, detail="A user with this email already exists"
        )

    activation_link = generate_activation_link(activation_token.token)
    background_tasks.add_task(
        email_sender.send_email,
        to=new_user.email,
        subject="Account activation link",
        body=activation_link,
    )

    return UserRegistrationResponseSchema(id=new_user.id, email=new_user.email)


@router.get(
    "/activate",
    summary="Activate a registered user",
    responses={
        400: {
            "model": ErrorResponseSchema,
            "description": "Invalid or expired activation token",
        },
    },
)
async def activate_user(
    db: DbDep,
    token: Annotated[str, Query(description="Token from the activation email link")],
) -> MessageResponseSchema:
    """
    Activate an inactive user account with their activation token.

    Endpoint uses GET method because the link is opened from an email.

    An already active account gets 200 OK with 'User already active', not an error.

    An expired link gets 400, the user can use '/resend-activation'
    to get a new activation link.
    """
    activation_token = await crud.get_activation_token(db=db, token=token)
    if activation_token is None:
        raise HTTPException(
            status_code=400, detail="Invalid or expired activation token"
        )

    user = activation_token.user
    if user.is_active:
        return MessageResponseSchema(message="User already active")

    if activation_token.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=400, detail="Invalid or expired activation token"
        )

    user.is_active = True
    await db.commit()
    return MessageResponseSchema(message="User activated successfully")


@router.post(
    "/resend-activation",
    summary="Resend activation email",
    responses={
        429: {
            "model": ErrorResponseSchema,
            "description": "Too many resend attempts. Try again later.",
        },
    },
)
@limiter.limit(EMAIL_RATE_LIMIT)
async def resend_activation_token(
    db: DbDep,
    request: Request,
    email_data: ResendActivationTokenRequestSchema,
    background_tasks: BackgroundTasks,
    email_sender: EmailSenderDep,
) -> MessageResponseSchema:
    """
    Resend email with an activation link to an inactive account.

    Endpoint returns identical message in all cases
    to avoid revealing if an email is registered or already active.

    Active accounts receive no email.

    At most 3 resend attempts per minute and 10 per hour from the same IP address.
    Further attempts return 429 until the limit resets.
    """
    user = await crud.get_user_by_email(db=db, email=email_data.email)
    if user is None or user.is_active:
        return MessageResponseSchema(
            message="If the email belongs to an inactive account, "
            "a new activation link has been sent"
        )

    activation_token = await crud.get_activation_token_by_user_id(
        db=db, user_id=user.id
    )
    if activation_token is None:
        activation_token = await crud.create_activation_token(db=db, user_id=user.id)
    else:
        if activation_token.expires_at <= datetime.now(timezone.utc):
            await crud.delete_activation_token(db=db, activation_token=activation_token)
            activation_token = await crud.create_activation_token(
                db=db, user_id=user.id
            )
    await db.commit()

    activation_link = generate_activation_link(activation_token.token)
    background_tasks.add_task(
        email_sender.send_email,
        to=user.email,
        subject="New account activation link",
        body=activation_link,
    )

    return MessageResponseSchema(
        message="If the email belongs to an inactive account, "
        "a new activation link has been sent"
    )


@router.post(
    "/login",
    summary="Log in a registered user",
    responses={
        401: {
            "model": ErrorResponseSchema,
            "description": "Provided email or password is incorrect",
        },
        403: {
            "model": ErrorResponseSchema,
            "description": "Account is not activated",
        },
        429: {
            "model": ErrorResponseSchema,
            "description": "Too many login attempts. Try again later.",
        },
    },
)
@limiter.limit(LOGIN_RATE_LIMIT)
async def login_user(
    db: DbDep, request: Request, login_data: UserLoginRequestSchema
) -> UserLoginResponseSchema:
    """
    Log in a registered user if their email and password are correct.

    User account must be activated to log in.

    An unknown email and a wrong password return the same 401,
    so the response does not reveal whether an email is registered.

    Returns access and refresh tokens if login is successful.

    At most 5 login attempts per minute and 30 per hour from the same IP address.
    Further attempts return 429 until the limit resets.
    """
    user = await crud.get_user_by_email(db=db, email=login_data.email)
    if user is None:
        raise HTTPException(
            status_code=401, detail="Provided email or password is incorrect"
        )
    if not await verify_hashed_password(login_data.password, user.hashed_password):
        raise HTTPException(
            status_code=401, detail="Provided email or password is incorrect"
        )
    if not user.is_active:
        raise HTTPException(
            status_code=403,
            detail="Account is not activated",
        )

    access_token = create_access_token(user_id=user.id)
    refresh_token = await crud.create_refresh_token_object(db=db, user_id=user.id)
    await db.commit()

    return UserLoginResponseSchema(
        access_token=access_token, refresh_token=refresh_token.token
    )


@router.get(
    "/me",
    summary="Get current user details",
    responses={
        401: {
            "model": ErrorResponseSchema,
            "description": "Access token is invalid, expired, or not an access token.",
        },
        403: {
            "model": ErrorResponseSchema,
            "description": "User is not active",
        },
    },
)
async def get_current_user_detail(
    current_user: CurrentUserDep,
) -> UserDetailResponseSchema:
    """
    Return current user details, including id, email, user group
    and whether the account is active.
    """
    return UserDetailResponseSchema.model_validate(current_user)


@router.get(
    "/me/profile",
    summary="Get your profile",
    responses={
        401: {
            "model": ErrorResponseSchema,
            "description": "Access token is invalid, expired, or not an access token.",
        },
        403: {
            "model": ErrorResponseSchema,
            "description": "User is not active.",
        },
    },
)
async def get_user_profile(
    db: DbDep,
    current_user: CurrentUserDep,
) -> UserProfileDetailSchema:
    """
    Return current user profile details, including first name,
    last name, avatar, gender, date of birth and short bio.

    If profile was never filled out, all fields are returned as `null`.
    """
    profile = await crud.get_user_profile_by_user_id(db=db, user_id=current_user.id)
    if profile is None:
        return UserProfileDetailSchema()

    return UserProfileDetailSchema.model_validate(profile)


@router.patch(
    "/me/profile",
    summary="Update your profile",
    responses={
        401: {
            "model": ErrorResponseSchema,
            "description": "Access token is invalid, expired, or not an access token.",
        },
        403: {
            "model": ErrorResponseSchema,
            "description": "User is not active.",
        },
    },
)
async def update_user_profile(
    db: DbDep,
    profile_data: UserProfileUpdateSchema,
    current_user: CurrentUserDep,
) -> UserProfileDetailSchema:
    """
    Update current user profile details, such as first name,
    last name, gender, date of birth and short bio.

    If the field was not included, it stays unchanged.
    A field can't be an empty string. Explicit `null` clears the field.
    """
    profile = await crud.get_or_create_user_profile(db=db, user_id=current_user.id)
    profile = await crud.update_user_profile(db=db, profile=profile, data=profile_data)

    await db.commit()
    return UserProfileDetailSchema.model_validate(profile)


@router.put(
    "/me/profile/avatar",
    summary="Upload your avatar",
    responses={
        401: {
            "model": ErrorResponseSchema,
            "description": "Access token is invalid, expired, or not an access token.",
        },
        403: {
            "model": ErrorResponseSchema,
            "description": "User is not active.",
        },
        413: {
            "model": ErrorResponseSchema,
            "description": f"File exceeds the {MAX_UPLOAD_MEGABYTES} MB limit.",
        },
        422: {
            "model": ErrorResponseSchema,
            "description": "The file is not an image, "
            "has an unsupported format or dimensions, or is damaged.",
        },
        429: {
            "model": ErrorResponseSchema,
            "description": "Too many upload attempts. Try again later.",
        },
        503: {
            "model": ErrorResponseSchema,
            "description": "Storage service is unavailable.",
        },
    },
)
@limiter.limit(AVATAR_UPLOAD_RATE_LIMIT)
async def upload_avatar(
    db: DbDep,
    file: UploadFile,
    current_user: CurrentUserDep,
    storage: ObjectStorageDep,
    request: Request,
) -> UserProfileDetailSchema:
    """
    Upload an avatar for your profile, replacing the previous one.

    Send the image as a `file` form field. Accepted formats are JPEG, PNG and WebP,
    up to 10 MB and 4096x4096 pixels.

    The image is cropped to a centred square and resized to 512x512 pixels.
    Its metadata, such as the location where a photo was taken, is removed.

    At most 5 avatar upload attempts per minute
    and 20 per hour from the same IP address.
    Further attempts return 429 until the limit resets.
    """
    image_data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(image_data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413, detail=f"File exceeds the {MAX_UPLOAD_MEGABYTES} MB limit."
        )

    try:
        profile = await handle_avatar_upload(
            db=db, user_id=current_user.id, data=image_data, storage=storage
        )
    except InvalidImageError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except StorageError:
        raise HTTPException(status_code=503, detail="Storage service unavailable")

    return UserProfileDetailSchema.model_validate(profile)


@router.get(
    "/avatars/{key:path}",
    summary="Get an avatar image",
    responses={
        200: {"content": {"image/webp": {}}, "description": "The avatar image."},
        404: {
            "model": ErrorResponseSchema,
            "description": "File is not found.",
        },
        503: {
            "model": ErrorResponseSchema,
            "description": "Storage service is unavailable.",
        },
    },
    response_class=Response,
)
async def serve_avatar(db: DbDep, key: str, storage: ObjectStorageDep) -> Response:
    """
    Return an avatar image. Public: no login needed, so the URL can be used directly
    in an `<img>` tag.

    Use the `avatar_url` from a profile. A replaced or deleted avatar returns 404.

    Each upload gets a new URL, so the image may be cached for a year.
    """
    if not await crud.is_avatar_in_use(db=db, key=key):
        raise HTTPException(status_code=404, detail="File not found")

    try:
        data = await storage.download(key)
    except StorageNotFoundError:
        raise HTTPException(status_code=404, detail="File not found")
    except StorageError:
        raise HTTPException(status_code=503, detail="Storage service unavailable")

    return Response(
        content=data,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.delete(
    "/me/profile/avatar",
    summary="Delete your avatar",
    status_code=204,
    responses={
        401: {
            "model": ErrorResponseSchema,
            "description": "Access token is invalid, expired, or not an access token.",
        },
        403: {
            "model": ErrorResponseSchema,
            "description": "User is not active.",
        },
    },
)
async def delete_avatar(
    db: DbDep, current_user: CurrentUserDep, storage: ObjectStorageDep
) -> None:
    """
    Delete your avatar. Your profile's `avatar_url` becomes `null`.

    Deleting when you have no avatar also returns 204 and changes nothing.
    """
    await handle_avatar_delete(db=db, user_id=current_user.id, storage=storage)


@router.post(
    "/refresh",
    summary="Get a new access token",
    responses={
        401: {
            "model": ErrorResponseSchema,
            "description": "Refresh token is invalid, expired, revoked, "
            "or not a refresh token.",
        },
        403: {
            "model": ErrorResponseSchema,
            "description": "User is not active",
        },
    },
)
async def refresh_access_token(
    db: DbDep, token_data: RefreshTokenRequestSchema
) -> RefreshTokenResponseSchema:
    """
    Exchange a valid refresh token for a new access token.

    The refresh token is not replaced;
    it stays valid until it expires or the user logs out.
    """
    try:
        user_id = decode_token(token_data.refresh_token, TokenTypeEnum.REFRESH)
    except InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

    token_object = await crud.get_refresh_token_object_by_token(
        db=db, token=token_data.refresh_token
    )
    if token_object is None:
        raise HTTPException(status_code=401, detail="Invalid token")

    user = token_object.user
    if not user.is_active:
        raise HTTPException(status_code=403, detail="User not active")

    return RefreshTokenResponseSchema(access_token=create_access_token(user_id))


@router.post(
    "/logout",
    status_code=204,
    summary="Log out user",
)
async def logout_user(db: DbDep, token_data: RefreshTokenRequestSchema) -> None:
    """
    Log out the user by deleting the provided refresh token.

    Endpoint is idempotent - repeated requests will return 204.

    The access token remains valid until it expires.
    """
    refresh_token_object = await crud.get_refresh_token_object_by_token(
        db=db, token=token_data.refresh_token
    )
    if refresh_token_object is None:
        return

    await crud.delete_refresh_token_object(
        db=db, refresh_token_object=refresh_token_object
    )
    await db.commit()


@router.post(
    "/change-password",
    summary="Change password",
    responses={
        400: {
            "model": ErrorResponseSchema,
            "description": "Old password is incorrect, "
            "or new password is the same as old one",
        },
        401: {
            "model": ErrorResponseSchema,
            "description": "Access token is invalid, expired, or not an access token.",
        },
        403: {
            "model": ErrorResponseSchema,
            "description": "User is not active, or is a demo account.",
        },
    },
)
async def change_password(
    db: DbDep, password_data: ChangePasswordRequestSchema, current_user: CurrentUserDep
) -> MessageResponseSchema:
    """
    Set a new password if the old one is provided and valid.

    Logs out all of the user’s sessions.

    If refresh_token is provided, that session stays logged in.

    Access tokens already issued remain valid until they expire.

    The demo account's password can't be changed.
    """
    if (
        settings.DEMO_USER_EMAIL
        and current_user.email == settings.DEMO_USER_EMAIL.lower()
    ):
        raise HTTPException(
            status_code=403, detail="The demo account's password can't be changed"
        )

    if not await verify_hashed_password(
        password_data.old_password, current_user.hashed_password
    ):
        raise HTTPException(status_code=400, detail="The old password is incorrect")

    if await verify_hashed_password(
        password_data.new_password, current_user.hashed_password
    ):
        raise HTTPException(
            status_code=400, detail="New password can not be the same as previous one"
        )

    current_user.hashed_password = await hash_password(password_data.new_password)

    await crud.delete_refresh_token_objects_by_user_id(
        db=db,
        user_id=current_user.id,
        current_token=password_data.refresh_token,
    )
    await db.commit()

    return MessageResponseSchema(message="New password set successfully")


@router.post(
    "/forgot-password",
    summary="Request password reset email",
    responses={
        429: {
            "model": ErrorResponseSchema,
            "description": "Too many password reset requests. Try again later.",
        },
    },
)
@limiter.limit(EMAIL_RATE_LIMIT)
async def forgot_password(
    db: DbDep,
    request: Request,
    email_data: ForgotPasswordRequestSchema,
    email_sender: EmailSenderDep,
    background_tasks: BackgroundTasks,
) -> MessageResponseSchema:
    """
    Request a password reset email containing a short-lived password reset token.

    The token is valid for 15 minutes by default,
    is single-use, and is used with /reset-password.

    Each request replaces any previous token.

    Endpoint returns identical message in all cases
    to avoid revealing if an email is registered and active.

    At most 3 password reset requests per minute
    and 10 per hour from the same IP address.
    Further attempts return 429 until the limit resets.
    """
    user = await crud.get_user_by_email(db=db, email=email_data.email)
    if user is None or not user.is_active:
        return MessageResponseSchema(
            message="If the email belongs to an active account, "
            "password reset instructions have been sent"
        )

    await crud.delete_password_reset_token_by_user_id(db=db, user_id=user.id)
    plain_token = generate_token()
    await crud.create_password_reset_token(
        db=db, user_id=user.id, plain_token=plain_token
    )
    await db.commit()

    password_reset_email_body = (
        f"Password reset token: {plain_token}\n\n"
        f"Token is valid for {settings.PASSWORD_RESET_TOKEN_LIFETIME_MINUTES} minutes."
    )
    background_tasks.add_task(
        email_sender.send_email,
        to=user.email,
        subject="Password reset token",
        body=password_reset_email_body,
    )

    return MessageResponseSchema(
        message="If the email belongs to an active account, "
        "password reset instructions have been sent"
    )


@router.post(
    "/reset-password",
    summary="Reset password",
    responses={
        400: {
            "model": ErrorResponseSchema,
            "description": "Password reset token is invalid or expired",
        },
    },
)
async def reset_password(
    db: DbDep, data: ResetPasswordRequestSchema
) -> MessageResponseSchema:
    """
    Set a new password with a valid password reset token.

    The token can be used once.

    All of the user’s sessions are logged out.
    """
    plain_token = data.password_reset_token
    hashed_token = hash_token(plain_token)

    password_reset_token = await crud.get_password_reset_token(
        db=db, token=hashed_token
    )
    if password_reset_token is None or password_reset_token.expires_at <= datetime.now(
        timezone.utc
    ):
        raise HTTPException(status_code=400, detail="Invalid or expired token")

    user = password_reset_token.user
    user.hashed_password = await hash_password(data.new_password)

    await crud.delete_refresh_token_objects_by_user_id(db=db, user_id=user.id)
    await crud.delete_password_reset_token_by_user_id(db=db, user_id=user.id)
    await db.commit()

    return MessageResponseSchema(message="Password reset successfully")


@router.post(
    "/users/{user_id}/activate",
    summary="Activate a user’s account manually",
    responses={
        401: {
            "model": ErrorResponseSchema,
            "description": "Access token is invalid, expired, or not an access token.",
        },
        403: {
            "model": ErrorResponseSchema,
            "description": "Caller is not an admin, or their account is inactive.",
        },
        404: {
            "model": ErrorResponseSchema,
            "description": "User is not found.",
        },
    },
)
async def admin_activate_user(
    db: DbDep,
    user_id: Id,
    admin: AdminUserDep,
) -> UserDetailResponseSchema:
    """
    Activate a user's account without the activation email. Admin only.

    Activating an account that is already active changes nothing and returns
    200 OK with the user's details.
    """
    user = await crud.get_user_by_id(db=db, user_id=user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    if not user.is_active:
        user.is_active = True
        await db.commit()

    return UserDetailResponseSchema.model_validate(user)


@router.post(
    "/users/{user_id}/change-group",
    summary="Change a user’s group",
    responses={
        401: {
            "model": ErrorResponseSchema,
            "description": "Access token is invalid, expired, or not an access token.",
        },
        403: {
            "model": ErrorResponseSchema,
            "description": "Caller is not an admin, their account is inactive, "
            "or they tried to change their own group.",
        },
        404: {
            "model": ErrorResponseSchema,
            "description": "User is not found",
        },
    },
)
async def admin_change_user_group(
    db: DbDep,
    user_id: Id,
    data: ChangeGroupRequestSchema,
    admin: AdminUserDep,
) -> UserDetailResponseSchema:
    """
    Move a user to another group. Admin only.

    Admins can change the group of any user except themselves, including
    demoting other admins.

    Requesting the group the user already has changes nothing and returns
    200 OK with the user's details.
    """
    if admin.id == user_id:
        raise HTTPException(
            status_code=403,
            detail="You cannot change your own group",
        )
    user = await crud.get_user_by_id(db=db, user_id=user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    if user.group.name != data.group_name:
        user_group = await crud.get_user_group_by_name(db=db, name=data.group_name)
        if user_group is None:
            raise HTTPException(status_code=500, detail="User group not found")

        user.group = user_group
        await db.commit()

    return UserDetailResponseSchema.model_validate(user)


@router.get(
    "/users",
    summary="List users",
    responses={
        401: {
            "model": ErrorResponseSchema,
            "description": "Access token is invalid, expired, or not an access token.",
        },
        403: {
            "model": ErrorResponseSchema,
            "description": "Caller is not an admin or their account is inactive.",
        },
    },
)
async def admin_list_users(
    db: DbDep,
    admin: AdminUserDep,
    params: Annotated[UserQueryParameters, Depends()],
    pagination: PaginationDep,
) -> Page[UserDetailResponseSchema]:
    """
    List users. Admin only.

    Filter users by their activation status and user group
    with 'is_active' and 'group' query parameters.

    Search users by their email, using 'search' query parameter.

    Sort users by id(default) and email, using 'sort_by' and 'sort_order'
    with 'asc'(default) or 'desc' for ascending or descending order.

    Use `page` and `page_size` to page through the results (at most 100 per request).
    """
    users = await crud.list_users(
        db=db, offset=pagination.offset, limit=pagination.page_size, params=params
    )
    items = [UserDetailResponseSchema.model_validate(user) for user in users]
    total = await crud.count_users(db=db, params=params)

    return pagination.get_page(items=items, total=total)
