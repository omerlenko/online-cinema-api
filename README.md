# Online Cinema API

[![CI](https://github.com/omerlenko/online-cinema-api/actions/workflows/ci-pipeline.yml/badge.svg?branch=main)](https://github.com/omerlenko/online-cinema-api/actions/workflows/ci-pipeline.yml)

Backend API for an online cinema platform where users can browse, purchase, and watch movies. Built with FastAPI and
async SQLAlchemy.

> 🚧 In active development.

Live API: https://cinema.omerlenko.dev/api/v1/movies (see [Deployment](#deployment))

## Features

**Accounts**

- Registration with email activation, login with JWT access and refresh tokens, and logout
- Password change, and password reset with an emailed single-use token
- User groups (user, moderator, admin) with permission checks
- Admin endpoints to list users, activate accounts and change groups, and a command to create the first admin
- Scheduled cleanup of expired tokens with Celery
- A profile with name, gender, date of birth and a short bio, and an avatar image stored in MinIO

**Movies**

- Public, paginated movie list with filters, search and sorting, and movie details
- Moderator endpoints to manage movies, genres, stars, directors and certifications
- Command to load a sample catalog of 100 movies
- Likes, dislikes and 1–10 ratings: every movie shows its counts and average rating, and the catalog sorts by likes or
  by a weighted rating
- A favorites list with the catalog's filters, search and sorting

**Cart**

- One cart per user: add and remove movies, clear the cart, and list it
- Movies the user already bought cannot be added
- Moderator view of any user's cart, and a warning before deleting a movie that is in carts

**Orders**

- Place an order from the cart, leaving out movies already bought or already in a pending order
- Order history with filters by date and status, search by movie name, and sorting; order details; cancellation
  before payment
- Moderator list of all orders, with a filter by user
- Movies that are in any order cannot be deleted

**Payments**

- Pay for an order on Stripe's hosted payment page (Stripe Checkout, in test mode)
- Prices checked again before payment, and one valid payment link per order
- Payment confirmation through signed Stripe webhooks: the payment is recorded, the order becomes paid, its movies
  leave the cart, and a confirmation email is sent
- A list of purchased movies, with the catalog's filters, search and sorting
- Payment history with filters by date and status, and a moderator list of all payments, with a filter by user
- Admin refunds through Stripe, recorded when Stripe confirms them: the order is canceled and a confirmation email is
  sent

## Tech Stack

- **Python 3.13**, **FastAPI**, **Pydantic v2**
- **PostgreSQL 18**, **SQLAlchemy 2.0** (async) with **asyncpg**, **Alembic** for migrations
- **JWT** authentication via **PyJWT**, **Argon2** password hashing via **pwdlib**
- **Celery** with **Redis** as the broker, and **Celery beat** for scheduled tasks
- **Stripe** Checkout for payments, via the async **stripe** Python library
- **MinIO** (S3-compatible object storage) for avatars, via **aioboto3**, and **Pillow** for image processing
- **Docker** and **Docker Compose**, **Mailpit** for email testing
- **Poetry** for dependency management
- **pytest** + **pytest-asyncio** + **pytest-cov** for testing
- **black**, **flake8**, **mypy** (strict) for code quality
- **GitHub Actions** for CI and automatic deployment to **AWS EC2**, with images stored in **GitHub Container Registry**
- **Caddy** as the reverse proxy, with automatic HTTPS certificates from Let's Encrypt
- **slowapi** for rate limiting

## Quick Start (Docker)

Requires [Docker](https://docs.docker.com/get-docker/) with Docker Compose.

```bash
git clone https://github.com/omerlenko/online-cinema-api.git
cd online-cinema-api
cp .env.example .env
docker compose up --build
```

This starts PostgreSQL, Redis, Mailpit and MinIO, applies database migrations, and starts the API with a Celery worker
and Celery beat.

- API: http://localhost:8000
- Interactive docs: http://localhost:8000/docs (every endpoint, parameter and error response is documented there)
- Health check (includes database connectivity): http://localhost:8000/health
- Mailpit (catches all outgoing emails, e.g. activation links): http://localhost:8025
- MinIO console (browse stored avatars; log in with `MINIO_ROOT_USER` and `MINIO_ROOT_PASSWORD` from `.env`):
  http://localhost:9001

```bash
docker compose down                                # stop all services (data is kept)
docker compose logs -f app                         # follow API logs
docker compose logs -f celery-worker celery-beat   # follow background task logs
docker compose run --rm app alembic current        # run a one-off command in the app image
```

### Trying it out

1. `POST /api/v1/accounts/register` with an email and password.
2. Open Mailpit (http://localhost:8025) and click the activation link.
3. `POST /api/v1/accounts/login` to receive an access token and a refresh token.
4. In the interactive docs, click **Authorize** and paste the access token to call protected endpoints such as
   `GET /api/v1/accounts/me`.
5. Fill in your profile with `PATCH /api/v1/accounts/me/profile`, e.g. `{"first_name": "Ada"}`, upload an image with
   `PUT /api/v1/accounts/me/profile/avatar`, and open the returned `avatar_url` in a browser.
6. Load the sample catalog (see [Loading sample movies](#loading-sample-movies)) and browse it without logging in,
   e.g. `GET /api/v1/movies?search=nolan&sort_by=imdb&sort_order=desc`.
7. Logged in, like a movie with `PUT /api/v1/movies/1/reaction` and `{"reaction": "like"}`, rate it with
   `PUT /api/v1/movies/1/rating` and `{"score": 8}`, add it to your favorites with `PUT /api/v1/movies/1/favorite`, and
   see your list with `GET /api/v1/movies/favorites`.
8. Add a movie to your cart with `POST /api/v1/cart/items` and `{"movie_id": 1}`, then view it with
   `GET /api/v1/cart`.
9. Place an order for the movies in your cart with `POST /api/v1/orders`, then see it with `GET /api/v1/orders`.
10. To pay, set `STRIPE_SECRET_KEY` in `.env` to a test-mode key from your Stripe dashboard (it starts with
    `sk_test_`), then run `docker compose up -d` so the containers pick it up. Call
    `POST /api/v1/orders/{order_id}/checkout`, open the returned `checkout_url`, and pay with the test card
    `4242 4242 4242 4242`, any future expiry date and any CVC. No real money is charged.
11. To have the payment confirmed, forward Stripe's events to your API with the
    [Stripe CLI](https://docs.stripe.com/stripe-cli) (see [Payment confirmation](#payment-confirmation)). The order
    then shows as `paid`, `GET /api/v1/movies/purchased` lists its movies, and `GET /api/v1/payments` shows the
    payment.

## Accounts and Security

- **Access tokens** are short-lived JWTs (15 minutes by default), sent as `Authorization: Bearer <token>`. They are
  stateless, so they cannot be revoked and stay valid until they expire, even after logout.
- **Refresh tokens** are long-lived JWTs (7 days by default), valid only while their row exists in the database.
  `POST /accounts/refresh` exchanges one for a new access token, and `POST /accounts/logout` deletes it. Each login
  creates its own refresh token, so logging out on one device does not affect others. A `type` claim stops them from
  being used as access tokens.
- **Passwords** are hashed with Argon2. Changing a password logs out the user's other sessions, and resetting it logs
  out all of them.
- **Password reset tokens** are stored hashed (SHA-256), work once, expire after 15 minutes, and are sent in the request
  body rather than a URL, so they do not end up in server logs. With no frontend, the email contains the token itself.
- **Activation uses GET**, because the link is opened from an email. Opening it twice is harmless.
- **No email enumeration** on resend activation, forgot password and login: they respond the same way whether or not
  the email is registered. Registration does return 409 for a taken email, which is accepted for usability.
- **Inactive accounts** cannot log in, refresh, or use existing access tokens.
- **Rate limits** on login, on the endpoints that send email, and on avatar upload (see
  [Rate limiting](#rate-limiting)).

### Rate limiting

Rate limits slow down password guessing, stop the API from being used to send mass email to other people's
addresses, and keep image processing from overloading the server. Each limit counts requests per client IP address,
and a request over the limit gets 429.

| Endpoint                                  | Limit per IP address         |
|-------------------------------------------|------------------------------|
| `POST /api/v1/accounts/login`             | 5 per minute and 30 per hour |
| `POST /api/v1/accounts/register`          | 3 per minute and 10 per hour |
| `POST /api/v1/accounts/resend-activation` | 3 per minute and 10 per hour |
| `POST /api/v1/accounts/forgot-password`   | 3 per minute and 10 per hour |
| `PUT /api/v1/accounts/me/profile/avatar`  | 5 per minute and 20 per hour |

Each endpoint counts separately. The limits are set in `src/core/rate_limit.py`, and tests clear the counters before
each test.

### User groups

Every account belongs to one group. New accounts start in `user`. Groups are read from the database on every request,
so a promotion or demotion takes effect immediately, even with an access token issued earlier.

| Group       | Can do                                                                                                    |
|-------------|-----------------------------------------------------------------------------------------------------------|
| `user`      | Use their own account, cart, favorites, orders and payments, and like and rate movies                     |
| `moderator` | Everything a user can do, plus manage the movie catalog and view any user's cart, all orders and payments |
| `admin`     | Everything a moderator can do, plus refund payments, list users, activate accounts and change user groups |

Moderators can view sales but not change them. Anything that changes money or accounts is left to admins.

- `GET /api/v1/accounts/users` lists users ([paginated](#pagination)), with filters by status and group, search by
  email, and sorting.
- `POST /api/v1/accounts/users/{user_id}/activate` activates an account without the email link.
- `POST /api/v1/accounts/users/{user_id}/change-group` moves a user to another group. Admins cannot change their own
  group, so there is always at least one admin.

### Creating the first admin

Admin rights can only be granted by an existing admin, so the first admin is created on the server:

```bash
docker compose exec app python -m src.accounts.create_admin admin@example.com
```

The command asks for the password at a hidden prompt, so it does not end up in shell history, and applies the same
rules as registration. Locally, use `poetry run python -m src.accounts.create_admin admin@example.com`.

## Profiles and Avatars

| Endpoint                                    | Effect                                                       |
|---------------------------------------------|--------------------------------------------------------------|
| `GET /api/v1/accounts/me/profile`           | Shows your profile                                           |
| `PATCH /api/v1/accounts/me/profile`         | Changes the fields you send                                  |
| `PUT /api/v1/accounts/me/profile/avatar`    | Uploads an avatar, replacing the previous one                |
| `DELETE /api/v1/accounts/me/profile/avatar` | Removes your avatar                                          |
| `GET /api/v1/accounts/avatars/{key}`        | Public: returns an avatar image (the profile's `avatar_url`) |

- A profile holds a first and last name, gender (`male` or `female`), date of birth and a short bio, all optional. It
  is created on the first change; until then every field is `null`.
- `PATCH` changes only the fields that are sent, and `null` clears a field. Empty strings are rejected, names can be up
  to 100 characters and the bio up to 255, and the date of birth must be between 1925-01-01 and today.
- **Avatars** can be JPEG, PNG or WebP, up to 10 MB and 4096×4096 pixels. The format is read from the file's content,
  not its name or the type the client sends. Other formats and damaged files get 422 with a specific message, and
  larger files 413.
- **Every image is processed**: turned upright using its EXIF orientation, cropped to a centred square, resized to
  512×512 and saved as WebP. Its metadata, such as the location where a photo was taken, is removed. The processing
  runs in a worker thread, so other requests are not blocked meanwhile.
- **Damaged files get 422, not 500.** Pillow raises many kinds of errors for broken images, so any error while reading
  an upload counts as a damaged file. This was checked against about 41,000 truncated and corrupted images.
- **Files live in MinIO**, an S3-compatible object store, in the `avatars` bucket, which is created on the first
  upload. The database keeps only each image's key, such as `12/3f9a….webp`, and every upload gets a new random key.
- **`avatar_url` is public**, so it works in an `<img>` tag without a login. Keys contain 32 random characters, so
  avatars cannot be guessed or listed. Only keys that a profile currently uses are served, so a replaced or deleted
  avatar returns 404 at once. The image behind a key never changes, so browsers may cache it for a year.
- **The order of steps keeps the profile and storage consistent.** A new image is stored first, then the profile is
  updated with its row locked, and only then is the old image deleted. If MinIO is down, the request gets 503 and
  nothing changes. If only deleting the old image fails, the request still succeeds and the leftover file is logged.
- Tests replace MinIO with an in-memory fake. The real storage client was checked by hand against MinIO.

## Movies

| Resource                                 | Anyone                                                | Moderator or admin                                |
|------------------------------------------|-------------------------------------------------------|---------------------------------------------------|
| Movies                                   | `GET /api/v1/movies`, `GET /api/v1/movies/{movie_id}` | `POST /api/v1/movies`, `PATCH` and `DELETE` by id |
| Genres, stars, directors, certifications | `GET /api/v1/movies/genres` (and `/stars`, …)         | `POST`, and `PUT` and `DELETE` by id              |

- A movie is identified by its name, release year and duration; a duplicate is rejected with 409.
- A movie refers to its certification, genres, stars and directors by id. Unknown ids are rejected with 400, and the
  message lists all of them.
- Ids, years and page numbers outside the database's integer range (ids from 1 to 2,147,483,647) are rejected with
  422 everywhere in the API, instead of failing inside the database.
- `PATCH` changes only the fields that are sent. A list such as `genre_ids` replaces the current links.
- Genre, star, director and certification names are unique regardless of letter case. Ones still used by a movie
  cannot be deleted (409).
- Deleting a movie that is in at least one cart is refused with 409, and the message says how many carts contain it.
  `?force=true` deletes it anyway and removes it from those carts.
- A movie that is in any order, whether pending, paid or canceled, cannot be deleted (409), even with `?force=true`,
  so order history always shows what was ordered.
- Logged in, `GET /api/v1/movies/purchased` lists the movies from your paid orders, and `GET /api/v1/movies/favorites`
  your favorites. Both take the same parameters as the movie list below. All three lists share one query function
  and differ only in the movies they start from.

### Browsing the catalog

`GET /api/v1/movies` returns a [page](#pagination) of movies. All query parameters are optional and can be combined:

| Parameter              | Effect                                                                                                       |
|------------------------|--------------------------------------------------------------------------------------------------------------|
| `year_from`, `year_to` | Release year range, both ends included                                                                       |
| `min_imdb`             | Minimum IMDb rating (0–10)                                                                                   |
| `min_meta_score`       | Minimum Metascore (0–100); movies without one are left out                                                   |
| `genre_id`             | Only movies in this genre                                                                                    |
| `search`               | Matches part of the name, description, or a genre, star or director name, ignoring case                      |
| `sort_by`              | `id` (default), `name`, `year`, `time`, `imdb`, `votes`, `meta_score`, `gross`, `price`, `likes` or `rating` |
| `sort_order`           | `asc` (default) or `desc`                                                                                    |

Movies without a Metascore, box office figure or rating are listed last in both orders. Ties are ordered by id, so
paging never skips or repeats a movie.

There are two kinds of popularity: `votes` sorts by IMDb's vote count, and `likes` by likes on this platform.
`imdb` sorts by IMDb's rating, and `rating` by this platform's users (see [Ratings](#likes-ratings-and-favorites)).

### Likes, ratings and favorites

| Endpoint                                    | Effect                                                 |
|---------------------------------------------|--------------------------------------------------------|
| `GET /api/v1/movies/{movie_id}/reaction`    | Your reaction: `like`, `dislike` or `null`             |
| `PUT /api/v1/movies/{movie_id}/reaction`    | Likes or dislikes a movie, with `{"reaction": "like"}` |
| `DELETE /api/v1/movies/{movie_id}/reaction` | Removes your reaction                                  |
| `GET /api/v1/movies/{movie_id}/rating`      | Your score, or `null`                                  |
| `PUT /api/v1/movies/{movie_id}/rating`      | Rates a movie from 1 to 10, with `{"score": 8}`        |
| `DELETE /api/v1/movies/{movie_id}/rating`   | Removes your rating                                    |
| `GET /api/v1/movies/{movie_id}/favorite`    | Whether the movie is in your favorites                 |
| `PUT /api/v1/movies/{movie_id}/favorite`    | Adds a movie to your favorites                         |
| `DELETE /api/v1/movies/{movie_id}/favorite` | Removes it from your favorites                         |
| `GET /api/v1/movies/favorites`              | Lists your favorites ([paginated](#pagination))        |

- Every logged-in user can like, rate and keep favorites. An unknown movie returns 404.
- Each user has at most one reaction, one rating and one favorite entry per movie. `PUT` sets or replaces it, so
  sending it twice changes nothing, and `DELETE` returns 204 also when there was nothing to remove. Each is stored as
  one row with `(movie_id, user_id)` as its primary key, written with `INSERT ... ON CONFLICT`, so two requests at the
  same moment cannot create duplicates. The rows are deleted together with their movie.
- Setting a reaction returns the movie's new like and dislike counts, and setting a rating returns its new average
  and number of ratings, so a client can update its page without loading the movie again.
- Every movie in the catalog, the purchased and favorites lists and the movie details shows `likes`, `dislikes`,
  `average_rating` (one decimal, `null` without ratings) and `rating_count`. The database computes them in the same
  query as the movies, with a subquery per value, mapped as SQLAlchemy `column_property` attributes that are loaded
  only where movies are shown.
- **Sorting by `rating` uses a weighted average,** so a movie with one 10/10 rating does not rank above one with
  many 9/10 ratings. Every movie is treated as if it also had 5 ratings of 5.5:
  `(sum of scores + 5 × 5.5) / (number of ratings + 5)`. A movie needs about 5 real ratings before they outweigh
  the neutral ones. The displayed `average_rating` stays the plain average.

### Loading sample movies

```bash
docker compose exec app python -m src.movies.seed
```

Locally, use `poetry run python -m src.movies.seed`. The file is validated with the same rules as `POST /api/v1/movies`
and saved in one transaction, so a failed run changes nothing. Running it again skips movies that already exist.

The 100 sample movies have original descriptions written for this project. Ratings, votes and box office figures are
approximate, and the data is not affiliated with or taken from IMDb.

## Cart

| Endpoint                               | Effect                                                      |
|----------------------------------------|-------------------------------------------------------------|
| `GET /api/v1/cart`                     | Lists the movies in your cart, in the order they were added |
| `POST /api/v1/cart/items`              | Adds a movie, with `{"movie_id": 1}`                        |
| `DELETE /api/v1/cart/items/{movie_id}` | Removes a movie                                             |
| `DELETE /api/v1/cart`                  | Removes every movie                                         |
| `GET /api/v1/cart/users/{user_id}`     | Moderator or admin: lists any user's cart                   |

- Every cart endpoint requires login. The 401 without a token tells a client to ask the user to sign up or log in.
- The cart is created on the first add. Listing, removing and clearing never create one.
- A movie the user already bought cannot be added (409). A movie in a pending order can be, since that order may still
  be canceled.
- Items are identified by the movie id, and each item shows the movie's name, year, price and genres, and when it was
  added.
- Two first adds at the same moment share one cart (`INSERT ... ON CONFLICT DO NOTHING`), and the same movie added
  twice at once gets 409 from a unique constraint.
- The cart is not paginated, because it holds only the few movies a user is about to buy.

## Orders

| Endpoint                                  | Effect                                                     |
|-------------------------------------------|------------------------------------------------------------|
| `POST /api/v1/orders`                     | Places an order for the movies in your cart                |
| `GET /api/v1/orders`                      | Lists your orders ([paginated](#pagination)), newest first |
| `GET /api/v1/orders/{order_id}`           | Shows one of your orders                                   |
| `POST /api/v1/orders/{order_id}/checkout` | Starts paying for a pending order ([Payments](#payments))  |
| `POST /api/v1/orders/{order_id}/cancel`   | Cancels one of your pending orders                         |
| `GET /api/v1/orders/all`                  | Moderator or admin: lists every user's orders              |

- Each order shows its date, status (`pending`, `paid` or `canceled`), total, and its movies with the price at the time
  of the order, so later price changes do not alter past orders.
- Movies already bought, or already in another pending order, are left out of the new order and listed in
  `excluded_movies` with the reason. An empty cart returns 400, and a cart where every movie is left out returns 409.
- Placing an order does not change the cart.
- The same cart ordered twice at the same moment creates one order: the cart row is locked (`SELECT ... FOR UPDATE`)
  until the first order is saved, so the second request sees it and returns 409. The test suite cannot send truly
  parallel requests, so this was checked by hand with two database connections.
- Only pending orders can be canceled. Canceling a canceled order returns 200 and changes nothing, and a paid order
  returns 409. Canceling also expires the order's payment link. A paid order is canceled only by a
  [refund](#refunds).
- Another user's order returns 404, as if it did not exist.

Both lists take these optional query parameters, and `GET /api/v1/orders/all` also takes `user_id`:

| Parameter              | Effect                                                           |
|------------------------|------------------------------------------------------------------|
| `date_from`, `date_to` | Date range (`YYYY-MM-DD`, UTC), both days included               |
| `status`               | `pending`, `paid` or `canceled`                                  |
| `search`               | Orders with a movie whose name contains this text, ignoring case |
| `sort_order`           | `desc` (default, newest first) or `asc`                          |

## Payments

Payments use [Stripe Checkout](https://docs.stripe.com/payments/checkout), Stripe's hosted payment page, in test mode.

1. `POST /api/v1/orders/{order_id}/checkout` returns a `checkout_url` for one of your pending orders.
2. The client sends the user to that URL, and the user pays on Stripe's page.
3. Stripe sends the user back to `GET /api/v1/payments/success`, or to `GET /api/v1/payments/cancel` if they leave
   without paying.

- **Prices are checked again before payment.** If a movie's price changed after the order was placed, the order is
  updated to the new prices and checkout returns 409, so the user sees the new total before paying.
- **An order has one valid payment link at a time.** Starting checkout again expires the previous link, and so does
  canceling the order. If the previous link was already paid, checkout and cancel return 409. The order row is locked
  during checkout and cancel, so two requests for the same order cannot both create a link.
- **The return pages are public and change nothing.** Anyone can open the success URL without paying, so only a
  confirmation from Stripe may mark an order as paid.
- Stripe does not accept payments below $0.50, so smaller totals return 400.
- If Stripe cannot be reached or rejects a request, the API returns 502 and logs Stripe's error. Stripe's message is
  not shown to the client.
- Stripe is called through a small gateway class. Tests replace it with a fake, so they never contact Stripe. The
  real calls were checked by hand in test mode, including a paid link that cannot be expired.

### Payment confirmation

Stripe reports payments and refunds by calling `POST /api/v1/payments/webhook`. Two event types are used:
`checkout.session.completed` confirms a payment, and `charge.refunded` confirms a refund (see [Refunds](#refunds)).

- **Every request must carry a valid `Stripe-Signature` header**, computed by Stripe with the webhook secret
  (`STRIPE_WEBHOOK_SECRET`). The URL is public, so the signature is the only proof that a request comes from Stripe.
  Requests with a missing or wrong signature, or a body that is not JSON, get 400.
- A confirmed payment records a `Payment` with one `PaymentItem` per movie, marks the order `paid`, removes its movies
  from the buyer's cart and emails a confirmation. The order row is locked while this happens.
- **Stripe can deliver the same event more than once.** An order that is already paid is left alone, and the payment
  intent id is unique, so a repeated event records nothing and sends no second email.
- Every correctly signed event gets 200, so Stripe does not keep retrying events that can never be processed, and
  events that cannot be applied change nothing. Other event types are ignored, and so are sessions that are not paid
  or have no order id, with a warning in the log. An unknown order, a link that is not the order's current one, a
  canceled order or an amount that differs from the order total is logged as an error for a person to check.
- An unexpected failure, such as the database being down, returns 500, and Stripe retries the event later.

To receive events locally, run the [Stripe CLI](https://docs.stripe.com/stripe-cli) next to the API and copy the
`whsec_...` secret it prints into `STRIPE_WEBHOOK_SECRET`:

```bash
stripe listen --events checkout.session.completed,charge.refunded --forward-to localhost:8000/api/v1/payments/webhook
stripe events resend <event_id>   # in another terminal: deliver an event again, e.g. to test repeated delivery
```

Tests send events signed in the test itself, with the same check as in production.

### Payment history

| Endpoint                                    | Effect                                                       |
|---------------------------------------------|--------------------------------------------------------------|
| `GET /api/v1/payments`                      | Lists your payments ([paginated](#pagination)), newest first |
| `GET /api/v1/payments/all`                  | Moderator or admin: lists every user's payments              |
| `POST /api/v1/payments/{payment_id}/refund` | Admin: refunds a payment ([Refunds](#refunds))               |

- Each payment shows its date, status, amount and order id, and its movies with the price paid. The moderator list
  also shows the user id.
- A payment is recorded only once Stripe confirms it, so its status is `successful` or, after a refund, `refunded`.
  `canceled` is accepted as a filter, because the project specification lists it, but no payment gets it: a checkout
  that is never paid cancels the order, and no payment is recorded.

Both lists take these optional query parameters, and `GET /api/v1/payments/all` also takes `user_id`:

| Parameter              | Effect                                             |
|------------------------|----------------------------------------------------|
| `date_from`, `date_to` | Date range (`YYYY-MM-DD`, UTC), both days included |
| `status`               | `successful`, `refunded` or `canceled`             |
| `sort_order`           | `desc` (default, newest first) or `asc`            |

### Refunds

1. An admin calls `POST /api/v1/payments/{payment_id}/refund`. The API asks Stripe to refund the full amount and
   returns 202. Nothing changes yet.
2. When Stripe has refunded the payment, it sends a `charge.refunded` event. The payment becomes `refunded`, the order
   becomes `canceled`, and the user gets a confirmation email. The movies leave the user's purchased list and can be
   bought again.

- **Only Stripe's confirmation changes the data**, as with payments. A refund made in the Stripe dashboard is recorded
  the same way.
- Only `successful` payments can be refunded; others return 409. If Stripe reports that the payment is already
  refunded, for example from the dashboard, the API also returns 409, and the webhook records the refund.
- The payment row is locked while a refund is recorded, and a payment that is already refunded is left alone, so a
  repeated event sends no second email.
- A partial refund, which can only be made in the dashboard, is logged as a warning and not recorded. An event for an
  unknown payment intent is logged as an error.
- If Stripe cannot be reached or rejects the request, the API returns 502.

## Pagination

Movie, user, order and payment lists take `page` (default 1, at most 2,147,483,647) and `page_size` (default 20, at
most 100), and return:

```json
{
  "items": [],
  "total": 42,
  "page": 2,
  "page_size": 20,
  "previous_page": "http://localhost:8000/api/v1/movies?genre_id=3&page=1&page_size=20",
  "next_page": "http://localhost:8000/api/v1/movies?genre_id=3&page=3&page_size=20"
}
```

`previous_page` and `next_page` keep the filters, search and sorting of the current request, and are `null` on the
first or last page. A page past the end returns an empty `items` list.

## Background Tasks

Celery beat schedules a task, run by a Celery worker every 60 minutes (`EXPIRED_TOKEN_CLEANUP_INTERVAL_MINUTES`), that
deletes expired activation, refresh and password reset tokens. To run it now:

```bash
docker compose exec celery-worker celery -A src.celery_app call src.accounts.tasks.purge_expired_tokens
```

Redis is used only as the broker and is not reachable from outside the Compose network. Tasks use their own database
engine without a connection pool, because every task run starts a new event loop.

## API Documentation Access

With `DOCS_REQUIRE_AUTH=True` (the default when the variable is not set), Swagger UI (`/docs`), ReDoc (`/redoc`) and
`/openapi.json` ask for the email and password of any active account, via HTTP Basic authentication. `.env.example`
sets it to `False`, so the docs are open in local development.

## Known Limitations

**Deployment**

- **Production email goes to Mailpit**, not to real inboxes, so an admin activates new accounts with the activate
  endpoint. A real provider needs only the `SMTP_*` settings.
- **Emails are sent from the API process**, so an email being sent during a restart, such as a deploy, can be lost.
  Moving email to Celery would add retries.
- **SSH is open to the internet**, because GitHub's runners have no fixed IP address. Login works with keys only.
- **Deploys cause a few seconds of downtime**, and a failed deploy is not rolled back automatically.
- **MinIO's free edition is no longer maintained or published as an image**, so the project uses Chainguard's rebuilt
  image, pinned to one build by its digest. Updating it is a manual change.
- **The server has 1 GB of memory.** It relies on swap, so the first request after a quiet period can be slower.

**Accounts**

- **Refresh tokens are stored unhashed**, and there is no rotation or reuse detection. A stolen refresh token stays
  valid until it expires or the user logs out.
- **Login response time** is not equalized between an unknown email and a wrong password.
- **One admin can remove the rights of all the others.**
- **Rate limits are kept in memory**, so they reset when the API restarts, for example on a deploy, and would not be
  shared between several API processes. People behind one IP address, such as an office, share one limit, while an
  attacker with many addresses gets around it.
- **Activation tokens appear in the server's access logs**, because the activation link is a `GET` opened from an
  email. They work once and expire after 24 hours.

**Profiles and avatars**

- **Avatars are visible to anyone who has the URL.** The URLs cannot be guessed, but there is no privacy setting.
- **A file whose deletion failed stays in storage.** It is logged, but nothing removes it later.

**Movies, cart, orders and payments**

- **Comments on movies, and notifications when a comment gets a reply or a like, are not implemented.**
- **Likes and ratings are counted on every catalog request**, by a subquery per value and movie. That is fast for this
  catalog; a much larger one would store the counts on the movie and update them on each change.
- **The weighted rating uses fixed numbers** (10 ratings of 5.5). A large platform would tune them, or use the
  average of all its ratings instead of 5.5.
- **The favorites list cannot be sorted by when a movie was added**, because that time is not stored.
- **Duplicate names are caught only by letter case.** "Sci-Fi" and "Science Fiction" are not detected.
- **In `PATCH`, `null` means "no change"**, so `meta_score` and `gross` cannot be cleared once set.
- **The genre filter takes one genre at a time.**
- **Search is a substring match** (`ILIKE`) without a full-text index: fine for this catalog size, not for a much
  larger one.
- **Users are not notified** when a moderator force-deletes a movie that is in their cart.
- **Payments run in Stripe's test mode**, and the return pages answer with JSON, since there is no frontend.
- **Only instant payment methods such as cards are confirmed.** Bank debits that settle days later are not handled.
- **Users cannot request a refund themselves.** Only an admin can refund a payment, for example after a support
  request.
- **Refunds are always for the whole payment.** A single movie from an order cannot be refunded.
- **Pending orders never expire.** A movie in a pending order cannot be ordered again until that order is canceled.
- **An ordered movie can never be deleted**, even when every order containing it was canceled, and there is no way to
  hide a movie from the catalog instead.

## Configuration

All settings are read from environment variables, loaded from `.env` both locally and on the server.

| Variable                                 | Description                                     | Local default           |
|------------------------------------------|-------------------------------------------------|-------------------------|
| `POSTGRES_DB`                            | Database name                                   | `cinema_db`             |
| `POSTGRES_USER`                          | Database user                                   | `admin`                 |
| `POSTGRES_PASSWORD`                      | Database password                               | —                       |
| `POSTGRES_HOST`                          | Database host                                   | `localhost`             |
| `POSTGRES_PORT`                          | Database port                                   | `5432`                  |
| `SMTP_HOST`                              | SMTP server host                                | `localhost`             |
| `SMTP_PORT`                              | SMTP server port                                | `1025`                  |
| `SMTP_USER`                              | SMTP username (optional)                        | —                       |
| `SMTP_PASSWORD`                          | SMTP password (optional)                        | —                       |
| `SMTP_USE_TLS`                           | Use STARTTLS when connecting to the SMTP server | `False`                 |
| `EMAIL_SENDER_ADDRESS`                   | "From" address of outgoing emails               | `noreply@example.com`   |
| `BASE_URL`                               | Public base URL for email links and Stripe      | `http://127.0.0.1:8000` |
| `API_VERSION_PREFIX`                     | Prefix for all API routes                       | `/api/v1`               |
| `ACTIVATION_TOKEN_LIFETIME_DAYS`         | Lifetime of account activation links            | `1`                     |
| `DOCS_REQUIRE_AUTH`                      | Require login to view the API documentation     | `False`                 |
| `JWT_SECRET_KEY`                         | Secret used to sign JWTs (required, 32+ chars)  | —                       |
| `JWT_ALGORITHM`                          | JWT signing algorithm                           | `HS256`                 |
| `JWT_ACCESS_TOKEN_LIFETIME_MINUTES`      | Access token lifetime                           | `15`                    |
| `JWT_REFRESH_TOKEN_LIFETIME_DAYS`        | Refresh token lifetime                          | `7`                     |
| `PASSWORD_RESET_TOKEN_LIFETIME_MINUTES`  | Lifetime of password reset tokens               | `15`                    |
| `EXPIRED_TOKEN_CLEANUP_INTERVAL_MINUTES` | How often expired tokens are deleted            | `60`                    |
| `REDIS_HOST`                             | Redis host (Celery broker)                      | `localhost`             |
| `REDIS_PORT`                             | Redis port                                      | `6379`                  |
| `STRIPE_SECRET_KEY`                      | Stripe secret key (required, test mode)         | —                       |
| `STRIPE_WEBHOOK_SECRET`                  | Verifies Stripe's webhooks (required)           | —                       |
| `STRIPE_CURRENCY`                        | Currency of payments                            | `usd`                   |
| `MINIO_ROOT_USER`                        | MinIO user, also used by the API (required)     | —                       |
| `MINIO_ROOT_PASSWORD`                    | MinIO password, 8+ chars (required)             | —                       |
| `MINIO_ENDPOINT_URL`                     | Address of MinIO's S3 API                       | `http://localhost:9000` |
| `MINIO_BUCKET`                           | Bucket that stores the avatars                  | `avatars`               |

In Docker Compose, the containers override the hosts to point at the other services (`db`, `mailpit`, `redis`), and the
API reaches MinIO at `http://minio:9000`.

Generate a real `JWT_SECRET_KEY` with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

## Local Development

Runs the API on your machine, with only the infrastructure in Docker. Requires Python 3.13,
[Poetry](https://python-poetry.org/) 2.x and Docker.

```bash
poetry install
cp .env.example .env
docker compose up -d db mailpit minio
poetry run alembic upgrade head
poetry run uvicorn src.main:app --reload
```

Stop the API container first (`docker compose stop app`) if the full stack is running, since both use port 8000.
Celery runs only in Docker Compose; the local API and the tests do not need it.

```bash
poetry run alembic revision --autogenerate -m "describe the change"   # create a migration
poetry run alembic check                                              # verify models match migrations
poetry run pytest --cov                                               # tests with coverage
poetry run black --check .                                            # formatting
poetry run flake8                                                     # linting
poetry run mypy .                                                     # type checks
```

Tests need PostgreSQL running (`docker compose up -d db`). They create a separate `<POSTGRES_DB>_test` database, roll
back every test's transaction, capture emails with a fake sender, and keep uploaded files in an in-memory fake, so
they need neither Mailpit nor MinIO.

## Deployment

Every merge into `main` is deployed automatically to an AWS EC2 server by `.github/workflows/ci-pipeline.yml`:

1. **Test:** formatting, linting, type checks, the migration check and the test suite.
2. **Build:** the Docker image is built. After a merge, it is pushed to GitHub Container Registry, tagged with the
   commit SHA and `latest`.
3. **Deploy:** GitHub Actions connects to the server over SSH, copies `docker-compose.prod.yaml` and the `Caddyfile`,
   pulls the image for that commit and restarts the services. Migrations run when the API container starts.
4. **Verify:** `https://cinema.omerlenko.dev/health` is called from outside the server, and the job fails if the API,
   the database or HTTPS does not respond.

Each stage runs only if the previous one passed. Pull requests run the first two stages, without pushing the image.

### Production setup

- The API, worker and beat run the same image from the registry, so nothing is built on the server.
- The domain `cinema.omerlenko.dev` points at the server's fixed IP address with a DNS `A` record.
- Only [Caddy](https://caddyserver.com) is public, on ports 80 and 443. It gets a Let's Encrypt certificate for the
  domain and renews it by itself, redirects HTTP to HTTPS, and forwards requests to the API over the internal Docker
  network. Its certificates are kept in a named volume, so redeploys reuse them. It rejects requests larger than
  12 MB with 413 and an empty body, so oversized uploads never reach the API. Uploads between the API's 10 MB limit
  and 12 MB get the API's own 413 with a JSON message.
- The API has no published port, so it can only be reached through Caddy. That is why it can trust the
  `X-Forwarded-For` header Caddy adds (`FORWARDED_ALLOW_IPS=*`), which gives logs and rate limits the visitor's real
  IP address.
- PostgreSQL and Redis have no published ports, and Mailpit's web UI listens only on `127.0.0.1`, because it shows
  every activation and password reset email.
- MinIO's S3 API has no published port either, so only the API reaches it, over the internal network. Its files are
  kept in a named volume, and its console listens only on `127.0.0.1`.
- Stripe sends payment and refund confirmations to `https://cinema.omerlenko.dev/api/v1/payments/webhook`,
  registered in the Stripe dashboard for `checkout.session.completed` and `charge.refunded`. Its signing secret is the
  server's `STRIPE_WEBHOOK_SECRET`.
- All services restart automatically after a crash or a reboot.
- Production settings live in a `.env` file on the server, readable only by its owner, never in the image or the
  repository. GitHub Secrets hold only what the pipeline needs to reach the server. A new required setting must be
  added to this file before the code that needs it is deployed, or the containers will not start.

To read emails on the server, open an SSH tunnel and visit http://localhost:8025. Add `-L 9001:localhost:9001` to the
same command to browse the stored avatars at http://localhost:9001:

```bash
ssh -L 8025:localhost:8025 ubuntu@<server-ip>
```

To roll back, run this on the server, from the folder with the Compose file:

```bash
IMAGE_TAG=<commit-sha> docker compose -f docker-compose.prod.yaml up -d
```

This changes the code only. Migrations are not reversed, so the older version must still work with the current schema.

## Project Structure

```
src/
├── accounts/       # registration, authentication, user groups, profiles and avatars, admin command, token
│                   # cleanup task
├── cart/           # shopping cart
├── core/           # settings, security (hashing, JWT), email sending, file storage, pagination, shared schemas
├── database/       # engine, sessions, declarative base
├── movies/         # movie catalog, likes, ratings, favorites and sample data command
├── orders/         # orders and order history
├── payments/       # Stripe gateway, checkout and cancel steps, webhook, payment history, refunds, return pages
├── celery_app.py   # Celery app and beat schedule
└── main.py         # FastAPI app, health check, protected docs
migrations/         # Alembic database migrations
commands/           # container entrypoint script
Caddyfile           # reverse proxy and HTTPS configuration for the production server
.github/            # CI and deployment pipeline
tests/
├── unit/           # pure logic, no database
├── integration/    # endpoints against a real test database
└── e2e/            # full user flows across several endpoints
```
