from datetime import date
from enum import Enum
from typing import Annotated

from pydantic import (
    BaseModel,
    AfterValidator,
    ConfigDict,
    EmailStr,
    BeforeValidator,
    Field,
    AliasPath,
    StringConstraints,
    field_validator,
    computed_field,
)

from src.accounts.models import UserGroupEnum, GenderEnum
from src.accounts.validators import validate_password_complexity
from src.core.config import get_settings
from src.core.schemas import SortOrderEnum

settings = get_settings()

Password = Annotated[str, AfterValidator(validate_password_complexity)]
Email = Annotated[
    EmailStr, BeforeValidator(lambda v: v.strip().lower() if isinstance(v, str) else v)
]
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
Info = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
]


class BaseEmailPasswordSchema(BaseModel):
    email: Email
    password: Password = Field(
        description="8-32 characters with upper and lower case letters, "
        "a digit and a special character (@$!%*?#&).",
        examples=["Password12345!"],
    )


class UserRegistrationRequestSchema(BaseEmailPasswordSchema):
    pass


class UserRegistrationResponseSchema(BaseModel):
    id: int
    email: Email

    model_config = ConfigDict(from_attributes=True)


class ResendActivationTokenRequestSchema(BaseModel):
    email: Email


class UserLoginRequestSchema(BaseEmailPasswordSchema):
    password: str = Field(examples=["Password12345!"])


class UserLoginResponseSchema(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class UserDetailResponseSchema(BaseModel):
    id: int
    email: str
    group_name: str = Field(validation_alias=AliasPath("group", "name"))
    is_active: bool

    model_config = ConfigDict(from_attributes=True, validate_by_name=True)


class UserProfileUpdateSchema(BaseModel):
    first_name: Name | None = None
    last_name: Name | None = None
    gender: GenderEnum | None = None
    date_of_birth: date | None = None
    info: Info | None = None

    @field_validator("date_of_birth")
    @classmethod
    def validate_date(cls, value: date | None) -> date | None:
        min_date = date(year=1925, month=1, day=1)
        max_date = date.today()
        if value is not None and not min_date <= value <= max_date:
            raise ValueError(f"Date of birth must be between {min_date} and {max_date}")

        return value


class UserProfileDetailSchema(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    avatar: str | None = Field(default=None, exclude=True)
    gender: GenderEnum | None = None
    date_of_birth: date | None = None
    info: str | None = None

    model_config = ConfigDict(from_attributes=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def avatar_url(self) -> str | None:
        if self.avatar is not None:
            return (
                f"{settings.BASE_URL}{settings.API_VERSION_PREFIX}"
                f"/accounts/avatars/{self.avatar}"
            )
        return None


class UserSortField(str, Enum):
    ID = "id"
    EMAIL = "email"


class UserQueryParameters(BaseModel):
    is_active: bool | None = None
    group: UserGroupEnum | None = None

    search: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None
    ) = None

    sort_by: UserSortField = UserSortField.ID
    sort_order: SortOrderEnum = SortOrderEnum.ASC


class RefreshTokenRequestSchema(BaseModel):
    refresh_token: str


class RefreshTokenResponseSchema(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ChangePasswordRequestSchema(BaseModel):
    old_password: str
    new_password: Password
    refresh_token: str | None = None


class ForgotPasswordRequestSchema(BaseModel):
    email: Email


class ResetPasswordRequestSchema(BaseModel):
    new_password: Password
    password_reset_token: str


class ChangeGroupRequestSchema(BaseModel):
    group_name: UserGroupEnum
