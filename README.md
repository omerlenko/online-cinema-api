# Online Cinema API

[![CI](https://github.com/omerlenko/online-cinema-api/actions/workflows/ci-pipeline.yml/badge.svg?branch=main)](https://github.com/omerlenko/online-cinema-api/actions/workflows/ci-pipeline.yml)
[![Live demo](https://img.shields.io/website?url=https%3A%2F%2Fcinema.omerlenko.dev%2Fhealth&label=live%20demo&up_message=online&down_message=offline)](https://cinema.omerlenko.dev/docs)
![Python 3.13](https://img.shields.io/badge/python-3.13-blue?logo=python&logoColor=white)
![mypy strict](https://img.shields.io/badge/mypy-strict-blue)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

**Online cinema backend with Stripe payments, running live on AWS.**

Built with FastAPI and async SQLAlchemy, it covers everything a movie fan does: sign up, search and filter a catalog
of 100 movies, like, rate and save favorites, then fill a cart and pay through Stripe Checkout. Behind it are JWT
authentication, payments confirmed by signed webhooks, and S3-compatible storage for avatars.

| Layer           | Technology                                                                                       |
|-----------------|--------------------------------------------------------------------------------------------------|
| API             | Python 3.13, FastAPI, Pydantic v2                                                                |
| Database        | PostgreSQL 18, SQLAlchemy 2.0 (async) with asyncpg, Alembic migrations                           |
| Auth            | JWT access and refresh tokens (PyJWT), Argon2 password hashing (pwdlib), rate limiting (slowapi) |
| Payments        | Stripe Checkout, confirmed by signed webhooks                                                    |
| Storage         | MinIO (S3-compatible) via aioboto3, image processing with Pillow                                 |
| Background jobs | Celery workers and Celery beat, Redis as the broker                                              |
| Infrastructure  | Docker Compose, Caddy (automatic HTTPS), AWS EC2, GitHub Container Registry                      |
| CI/CD           | GitHub Actions: lint, type check, test, build and deploy on every merge                          |
| Quality         | pytest (430+ tests, ~92% coverage), mypy strict, black, flake8                                   |

## Try it live

**Interactive docs:** https://cinema.omerlenko.dev/docs<br>
**API:** https://cinema.omerlenko.dev/api/v1/movies<br>
**Demo login:** `demo@omerlenko.dev` / `DemoPassword123!`

The docs ask for a login: use the demo account. It's shared and **restored every night at 03:00 UTC**, so feel free to
change anything. (Registering a new account works, but activation emails go to a private mail catcher, so the demo
account is the way in.)

**A five-minute tour:**

1. Browse the catalog without logging in, e.g. `GET /api/v1/movies?search=nolan&sort_by=imdb&sort_order=desc`.
2. In the docs, log in with `POST /api/v1/accounts/login`, copy the `access_token`, click **Authorize** and paste it.
3. Look around the demo account: its profile and avatar, favorites, purchased movies and payment history.
4. Like and rate a movie, then sort the catalog by `likes` or `rating`.
5. Buy something: place an order from the cart, start checkout, open the `checkout_url` and pay with Stripe's test
   card `4242 4242 4242 4242` (any future date, any CVC). Seconds later the order is `paid`. No real money is charged.

The demo account is a regular user. To try the moderator and admin features, such as managing the catalog or refunding
payments, [run it locally](#running-it-locally) and [create an admin](#accounts-and-security) with one command.

## Highlights

- **Real payment flow.** Users pay on Stripe's checkout page, and an order only becomes paid when Stripe confirms it
  with a signed webhook. The "payment successful" page is public, so it's never trusted. Refunds work the same way,
  and duplicate events are ignored.
- **Live, and deployed automatically.** The API runs on AWS with HTTPS on its own domain. Every merge is tested, built
  into a Docker image, deployed and health-checked, with no manual steps.
- **Safe under concurrent requests.** Checkout, cancellation and payment updates lock the rows they change in
  PostgreSQL, so an order can't be paid twice. Carts, likes, ratings and favorites are written with
  `INSERT ... ON CONFLICT`, so two identical requests at the same moment can't create duplicates.
- **Fair rating sort.** Sorting by rating uses a weighted average, so a movie with one 10/10 rating doesn't outrank
  one with a hundred 9/10s.
- **Careful avatar uploads.** Images are checked by their content, cropped to a square, resized, and stripped of
  metadata such as the location where a photo was taken. They're stored in S3-compatible storage and served through
  unguessable URLs that browsers can cache for a year.
- **One query behind every movie list.** The catalog, purchased movies and favorites share the same filtering,
  search, sorting and pagination code, and differ only in which movies they start from.
- **Protected against abuse.** Login, sign-up and password emails, avatar uploads and the docs login are rate limited
  per IP address, so passwords can't be guessed at scale and the API can't be used to send spam.
- **A demo that looks after itself.** The shared demo account is restored every night by a scheduled Celery task,
  and its password can't be changed, so it always works for the next visitor.

**Contents:** [Deployment](#deployment) · [How it works](#how-it-works) · [Testing](#testing) ·
[Conventions](#conventions) · [Running it locally](#running-it-locally) ·
[Trade-offs and limitations](#trade-offs-and-limitations) · [Project structure](#project-structure)

## Deployment

Every merge into `main` goes live automatically through `.github/workflows/ci-pipeline.yml`:

1. **Test:** formatting (black), linting (flake8), strict type checks (mypy), a check that the models match the
   migrations, and the full test suite against a real PostgreSQL database.
2. **Build:** a Docker image is built and pushed to GitHub Container Registry, tagged with the commit SHA.
3. **Deploy:** GitHub Actions connects to the server over SSH, copies the production Compose file and the
   `Caddyfile`, pulls the new image and restarts the services. Database migrations run when the API container starts.
4. **Verify:** the job calls `https://cinema.omerlenko.dev/health` from outside, and fails if the API, the database
   or HTTPS doesn't respond.

Each stage runs only if the one before it passed. Pull requests run the first two stages, without publishing the image.

### Production setup

- **One AWS EC2 server** runs every service with `docker-compose.prod.yaml`: the API, PostgreSQL, Redis, MinIO, a
  Celery worker, Celery beat, Mailpit and Caddy. The API, worker and beat use the same image from the registry, so
  nothing is built on the server, and every service restarts by itself after a crash or a reboot.
- **Only Caddy is public**, on ports 80 and 443. It gets and renews a Let's Encrypt certificate for
  `cinema.omerlenko.dev`, redirects HTTP to HTTPS, and rejects request bodies over 12 MB before they reach the API.
- **Nothing else has a public port.** The other services talk over the internal Docker network. Because only Caddy
  can reach the API, the API trusts the client IP address Caddy forwards (`FORWARDED_ALLOW_IPS=*`), so logs and rate
  limits see the real visitor.
- **Admin tools listen only on the server itself.** Mailpit's web UI and the MinIO console are bound to `127.0.0.1`
  and opened through an SSH tunnel: `ssh -L 8025:localhost:8025 -L 9001:localhost:9001 ubuntu@<server-ip>`.
- **Secrets stay on the server**, in a `.env` file readable only by its owner, never in the image or the repository.
  GitHub Secrets hold only what the pipeline needs to reach the server.
- **Stripe works in both directions.** The API calls Stripe to create checkout sessions and refunds, and Stripe
  reports the results to `https://cinema.omerlenko.dev/api/v1/payments/webhook`, registered for
  `checkout.session.completed` and `charge.refunded`.
- **Container logs are capped** at 30 MB per service, so they can't fill the disk over time.
- **MinIO runs from Chainguard's image**, pinned to one exact build by its digest, because MinIO no longer publishes
  free images of its own.

**Rolling back** means starting an older image by its commit SHA, from the folder with the Compose file:

```bash
IMAGE_TAG=<commit-sha> docker compose -f docker-compose.prod.yaml up -d
```

This rolls back the code only. Migrations aren't reversed, so the older version must still work with the current
database schema.

### The demo account

With `DEMO_USER_EMAIL` and `DEMO_USER_PASSWORD` set, a Celery beat task restores the demo account every night at
03:00 UTC: its password, profile and generated avatar, a few likes, ratings and favorites, two movies in the cart and
one paid order. Anything reviewers added is removed, including their orders and payments, so over time the catalog
doesn't fill up with movies the demo account has "already bought". Changing the demo account's password returns 403,
so nobody can lock the next visitor out.

The demo's paid order is written straight to the database, without a Stripe payment behind it, so an admin refund of
that one payment fails on Stripe's side.

To create or restore the account right away instead of waiting for the night, run this on the server:

```bash
docker compose -f docker-compose.prod.yaml exec app python -m src.accounts.demo
```

To get the same ready-made account locally, set both variables in `.env`, run `docker compose up -d` so the
containers pick them up, [load the sample movies](#running-it-locally), and run the same command without
`-f docker-compose.prod.yaml`.

## How it works

### Accounts and security

- **Access tokens** are JWTs valid for 15 minutes, sent as `Authorization: Bearer <token>`.
- **Refresh tokens** are JWTs valid for 7 days, and only while their row exists in the database.
  `POST /api/v1/accounts/refresh` exchanges one for a new access token, and `POST /api/v1/accounts/logout` deletes it.
  Every login creates its own refresh token, so logging out on one device doesn't affect others.
- **Passwords** are hashed with Argon2. Hashing is deliberately slow, so it runs in a worker thread and doesn't hold up
  other requests. Changing the password logs out the user's other sessions; resetting it logs out all of them.
- **Registration** sends an activation link by email, valid for 24 hours, and can be requested again. The link is a
  `GET`, because it's opened from an email client.
- **Password reset** emails a single-use token, valid for 15 minutes and stored only as a SHA-256 hash.
- **No email enumeration:** login, resending the activation link and forgotten-password requests answer the same way
  whether or not an email is registered. Registration itself does report a taken email (409), for usability.
- **Inactive accounts** can't log in, refresh tokens or use access tokens they already have.
- **The docs** (`/docs`, `/redoc` and `/openapi.json`) ask for the email and password of any active account. Locally,
  `.env.example` turns this off.
- **Rate limits** count requests per client IP address, and a request over the limit gets 429.

<details>
<summary>Rate limits by endpoint</summary>

| Endpoint                                  | Limit                          |
|-------------------------------------------|--------------------------------|
| `POST /api/v1/accounts/login`             | 5 per minute and 30 per hour   |
| `POST /api/v1/accounts/register`          | 3 per minute and 10 per hour   |
| `POST /api/v1/accounts/resend-activation` | 3 per minute and 10 per hour   |
| `POST /api/v1/accounts/forgot-password`   | 3 per minute and 10 per hour   |
| `PUT /api/v1/accounts/me/profile/avatar`  | 5 per minute and 20 per hour   |
| `/docs`, `/redoc`, `/openapi.json`        | 20 per minute and 100 per hour |

The docs check the password inside the rate-limited endpoint rather than in a FastAPI dependency. A dependency runs
before the limiter, so failed guesses would never be counted.

</details>

**User groups** are read from the database on every request, so a promotion or demotion applies at once, even to
access tokens issued earlier:

| Group       | Can do                                                                                                    |
|-------------|-----------------------------------------------------------------------------------------------------------|
| `user`      | Use their own account, cart, favorites, orders and payments, and like and rate movies                     |
| `moderator` | Everything a user can do, plus manage the movie catalog and view any user's cart, all orders and payments |
| `admin`     | Everything a moderator can do, plus refund payments, list users, activate accounts and change user groups |

Moderators can view sales but not change them; anything that moves money or changes accounts is left to admins.
Admins can't change their own group, so there's always at least one admin. Only an existing admin can grant admin
rights, so the first one is created with a command, which asks for the password at a hidden prompt so it doesn't end
up in the shell history:

```bash
docker compose exec app python -m src.accounts.create_admin admin@example.com
```

That's the local form; on the server, add `-f docker-compose.prod.yaml` after `docker compose`.

### Profiles and avatars

- **A profile** holds a first and last name, gender, date of birth and a short bio, all optional. It's created on the
  first change; until then every field is `null`. `PATCH` changes only the fields that are sent, and `null` clears a
  field.
- **Avatars** can be JPEG, PNG or WebP, up to 10 MB and 4096×4096 pixels. The format is read from the file's content,
  not from its name or the type the client claims, and other formats or damaged files get 422 with a specific message.
- **Every image is processed:** turned upright using its EXIF orientation, cropped to a centred square, resized to
  512×512 and saved as WebP, without any of the original metadata. The processing runs in a worker thread, so other
  requests aren't blocked meanwhile.
- **The database keeps only each image's key**, such as `12/3f9a….webp`, and every upload gets a new random key. The
  32 random characters mean avatars can't be guessed or listed, and only keys a profile currently uses are served, so
  a replaced or deleted avatar disappears at once.
- **The steps run in a safe order:** the new image is stored first, then the profile is updated with its row locked,
  and only then is the old image deleted. If storage is down, the request gets 503 and nothing changes.

### Movie catalog

`GET /api/v1/movies` is public and [paginated](#conventions). It filters by release years, IMDb rating, Metascore and
genre, searches names, descriptions, genres, stars and directors, and sorts by 11 fields. Logged-in users also have
`GET /api/v1/movies/purchased` and `GET /api/v1/movies/favorites`, which take the same parameters, because all three
lists use one query function.

<details>
<summary>Catalog query parameters</summary>

| Parameter              | Effect                                                                                                       |
|------------------------|--------------------------------------------------------------------------------------------------------------|
| `year_from`, `year_to` | Release year range, both ends included                                                                       |
| `min_imdb`             | Minimum IMDb rating (0–10)                                                                                   |
| `min_meta_score`       | Minimum Metascore (0–100); movies without one are left out                                                   |
| `genre_id`             | Only movies in this genre                                                                                    |
| `search`               | Matches part of the name, description, or a genre, star or director name, ignoring case                      |
| `sort_by`              | `id` (default), `name`, `year`, `time`, `imdb`, `votes`, `meta_score`, `gross`, `price`, `likes` or `rating` |
| `sort_order`           | `asc` (default) or `desc`                                                                                    |

Movies without a value for the sort field are listed last in both directions, and ties are broken by id, so paging
never skips or repeats a movie. `votes` and `imdb` sort by IMDb's numbers; `likes` and `rating` sort by what this
platform's users think.

</details>

**Likes, ratings and favorites:**

- Each user can have one reaction (`like` or `dislike`), one rating (1 to 10) and one favorite entry per movie, at
  `/api/v1/movies/{movie_id}/reaction`, `/rating` and `/favorite`. `GET` shows yours (or `null`), `PUT` sets or
  replaces it, and `DELETE` removes it, returning 204 even when there was nothing to remove.
- Each is one row with `(movie_id, user_id)` as its primary key, and the rows are deleted together with their movie.
- Every movie shows `likes`, `dislikes`, `average_rating` (one decimal, `null` without ratings) and `rating_count`.
  The database computes them in the same query as the movies, with correlated subqueries mapped as SQLAlchemy
  `column_property` attributes, much like Django's `annotate`. They're loaded only where they're shown.
- **The rating sort** counts every movie as if it also had 5 neutral ratings of 5.5:
  `(sum of scores + 5 × 5.5) / (number of ratings + 5)`. After about 5 real ratings, the real ones outweigh the
  neutral ones. The `average_rating` field still shows the plain average.

**Managing the catalog** is for moderators and admins:

- Movies, genres, stars, directors and certifications have create, update and delete endpoints. A movie is identified
  by its name, release year and duration, and the names of genres, stars, directors and certifications are unique
  regardless of letter case.
- Deleting a movie that's in someone's cart returns 409 with the number of carts; `?force=true` deletes it anyway and
  removes it from those carts. A movie that's in any order can never be deleted, so order history always shows what
  was ordered.
- The [seed command](#running-it-locally) loads 100 sample movies, validated with the same rules as the API and saved
  in one transaction. The descriptions were written for this project; ratings, votes and box office figures are
  approximate.

### Cart and orders

- **The cart** holds the movies a user is about to buy. It's created on the first add, and a movie the user already
  owns can't be added (409). Moderators can view any user's cart.
- **`POST /api/v1/orders`** places an order for the movies in the cart, at their current prices. Movies already bought,
  or already in another pending order, are left out and listed in `excluded_movies` with the reason. The cart row is
  locked while the order is created, so placing the same cart twice at once creates one order.
- **Orders** are `pending`, `paid` or `canceled`. Users see their own orders with filters by date, status and movie
  name; moderators see everyone's. A pending order can be canceled at any time, a paid one only through a refund.

### Payments

Payments use [Stripe Checkout](https://docs.stripe.com/payments/checkout), Stripe's hosted payment page, in test mode:

1. `POST /api/v1/orders/{order_id}/checkout` creates a Stripe checkout session and returns its `checkout_url`.
2. The user pays on Stripe's page, and Stripe sends them back to `/api/v1/payments/success`, which changes nothing.
3. Stripe calls the webhook with `checkout.session.completed`. The API checks the signature, locks the order, checks
   the amount, records the payment with one item per movie, marks the order paid, removes its movies from the cart and
   emails a confirmation.

Details that keep this correct:

- **Signatures are checked first.** A webhook without a valid `Stripe-Signature` header gets 400 before its event is
  processed, because the URL is public and the signature is the only proof a request comes from Stripe.
- **Prices are checked again** when checkout starts. If a price changed since the order was placed, the order is
  updated and checkout returns 409, so the user sees the new total before paying.
- **An order has one valid payment link at a time.** Starting checkout again, or canceling the order, expires the
  previous link, and links expire by themselves after 35 minutes. If the previous link was already paid, checkout and
  cancel return 409.
- **Repeated events change nothing,** because Stripe may deliver an event more than once: a paid order is left alone,
  and the payment intent id is unique.
- **Every correctly signed event gets 200,** even one that can't be applied, so Stripe doesn't retry it forever; those
  are logged for a person to check. An unexpected failure returns 500, and Stripe tries again later.
- **Refunds:** an admin calls `POST /api/v1/payments/{payment_id}/refund`, which asks Stripe for a full refund and
  returns 202. When Stripe sends `charge.refunded`, the payment becomes `refunded`, the order `canceled`, and the user
  gets an email. A refund made in the Stripe dashboard is recorded the same way.
- **Payment history:** users see their payments, with the movies and prices paid; moderators see everyone's.
- **Stripe is called through a small gateway class** with its own errors. If Stripe can't be reached, the API returns
  502 and logs Stripe's message without showing it to the client.

### Background tasks

Celery beat schedules two tasks, run by a Celery worker: deleting expired activation, refresh and password reset
tokens every hour, and [restoring the demo account](#the-demo-account) every night. Redis is only the message broker
and isn't reachable from outside the Docker network. Tasks use their own database engine without a connection pool,
because every task run starts a new event loop.

## Testing

With the dependencies installed ([development without Docker](#running-it-locally)) and PostgreSQL running
(`docker compose up -d db`):

```bash
poetry run pytest --cov
```

- **Integration tests** call the endpoints through an HTTP client against a real PostgreSQL test database, created as
  `<POSTGRES_DB>_test`. Every test runs inside a transaction that's rolled back afterwards, so tests never see each
  other's data.
- **Unit tests** cover logic without a database: password rules, tokens, settings, the sample-data loader and image
  processing.
- **End-to-end tests** walk through whole user journeys across many endpoints: registering, activating and logging
  in; a moderator adding movies that a visitor then finds; and placing and paying for an order.
- **Outside services are replaced with fakes:** Stripe, file storage and email each have an in-memory stand-in, so
  tests never touch the network. Webhook tests send events signed in the test itself and checked with the same code as
  in production.
- The real Stripe and MinIO clients were tested by hand against Stripe's test mode and a local MinIO.

## Conventions

- **Lists** take `page` (default 1) and `page_size` (default 20, at most 100), and return `items`, `total`, `page`,
  `page_size`, and links to the `previous_page` and `next_page` that keep the current filters and sorting.
- **Errors** are JSON with a `detail` field. Request validation errors (422) list every invalid field; the others give
  a short message that's safe to show to a user.
- **Numbers** outside the database's range, such as ids above 2,147,483,647, are rejected with 422 instead of
  reaching the database.
- **Another user's order** returns 404, as if it didn't exist.

## Running it locally

Requires [Docker](https://docs.docker.com/get-docker/) with Docker Compose.

```bash
git clone https://github.com/omerlenko/online-cinema-api.git
cd online-cinema-api
cp .env.example .env
docker compose up --build
docker compose exec app python -m src.movies.seed   # in another terminal: load the 100 sample movies
```

This starts the API with PostgreSQL, Redis, MinIO, Mailpit, a Celery worker and Celery beat, and applies the
migrations.

- **API docs:** http://localhost:8000/docs (`/` redirects there)
- **Mailpit**, which catches every email, such as activation links: http://localhost:8025
- **MinIO console**, to browse stored avatars: http://localhost:9001 (log in with `MINIO_ROOT_USER` and
  `MINIO_ROOT_PASSWORD` from `.env`)

To try payments, forward Stripe's events to the API with the [Stripe CLI](https://docs.stripe.com/stripe-cli):

```bash
stripe listen --events checkout.session.completed,charge.refunded --forward-to localhost:8000/api/v1/payments/webhook
```

Put the `whsec_...` secret it prints in `STRIPE_WEBHOOK_SECRET`, and a test-mode key from your Stripe dashboard (it
starts with `sk_test_`) in `STRIPE_SECRET_KEY`. Then run `docker compose up -d` so the containers pick up both.

<details>
<summary>Development without Docker for the API</summary>

Requires Python 3.13 and [Poetry](https://python-poetry.org/) 2.x. The services still run in Docker:

```bash
poetry install
cp .env.example .env   # if you haven't already
docker compose up -d db mailpit minio
poetry run alembic upgrade head
poetry run uvicorn src.main:app --reload
```

The checks CI runs:

```bash
poetry run black --check .
poetry run flake8
poetry run mypy .
poetry run alembic check
poetry run pytest --cov
```

</details>

<details>
<summary>Configuration</summary>

All settings are environment variables, read from `.env` locally and on the server. In Docker Compose, the containers
override the hosts so they point at the other services.

| Variable                                 | Purpose                                                    | Default                 |
|------------------------------------------|------------------------------------------------------------|-------------------------|
| `POSTGRES_DB`, `POSTGRES_USER`           | Database name and user                                     | required                |
| `POSTGRES_PASSWORD`                      | Database password                                          | required                |
| `POSTGRES_HOST`, `POSTGRES_PORT`         | Database address                                           | required                |
| `JWT_SECRET_KEY`                         | Signs the tokens; at least 32 characters                   | required                |
| `JWT_ALGORITHM`                          | Token signing algorithm                                    | `HS256`                 |
| `JWT_ACCESS_TOKEN_LIFETIME_MINUTES`      | Access token lifetime                                      | `15`                    |
| `JWT_REFRESH_TOKEN_LIFETIME_DAYS`        | Refresh token lifetime                                     | `7`                     |
| `ACTIVATION_TOKEN_LIFETIME_DAYS`         | Lifetime of activation links                               | `1`                     |
| `PASSWORD_RESET_TOKEN_LIFETIME_MINUTES`  | Lifetime of password reset tokens                          | `15`                    |
| `EXPIRED_TOKEN_CLEANUP_INTERVAL_MINUTES` | How often expired tokens are deleted                       | `60`                    |
| `STRIPE_SECRET_KEY`                      | Stripe API key (test mode)                                 | required                |
| `STRIPE_WEBHOOK_SECRET`                  | Verifies Stripe's webhook signatures                       | required                |
| `STRIPE_CURRENCY`                        | Currency of payments                                       | `usd`                   |
| `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD` | MinIO credentials, also used by the API                    | required                |
| `MINIO_ENDPOINT_URL`                     | Address of MinIO's S3 API                                  | `http://localhost:9000` |
| `MINIO_BUCKET`                           | Bucket for avatars                                         | `avatars`               |
| `SMTP_HOST`, `SMTP_PORT`                 | Mail server                                                | `localhost`, `1025`     |
| `SMTP_USER`, `SMTP_PASSWORD`             | Mail server login, if it needs one                         | none                    |
| `SMTP_USE_TLS`                           | Use STARTTLS                                               | `False`                 |
| `EMAIL_SENDER_ADDRESS`                   | "From" address of emails                                   | `noreply@example.com`   |
| `REDIS_HOST`, `REDIS_PORT`               | Celery broker                                              | `localhost`, `6379`     |
| `BASE_URL`                               | Public address, used in email links and Stripe return URLs | `http://127.0.0.1:8000` |
| `API_VERSION_PREFIX`                     | Prefix of every API route                                  | `/api/v1`               |
| `DOCS_REQUIRE_AUTH`                      | Ask for a login on the docs                                | `True`                  |
| `DEMO_USER_EMAIL`, `DEMO_USER_PASSWORD`  | Turn on the nightly demo account reset                     | none                    |

Generate a `JWT_SECRET_KEY` with `python -c "import secrets; print(secrets.token_urlsafe(64))"`.

</details>

## Trade-offs and limitations

Deliberate choices for a project of this size, and what would change at a larger scale:

- **One server, so deploys cause a few seconds of downtime,** and a failed deploy isn't rolled back automatically;
  the previous image has to be started by hand.
- **SSH is open to the internet,** because GitHub's runners have no fixed IP address. Only key-based login is allowed.
- **Email goes to Mailpit, not to real inboxes,** so new users can't activate their accounts on the live server.
  Switching to a real email provider only needs the `SMTP_*` settings.
- **Emails are sent from the API process.** One that's being sent during a restart, such as a deploy, can be lost.
  Sending email through Celery would add retries.
- **Access tokens can't be revoked.** After logout, an access token keeps working until it expires, at most 15 minutes
  after it was issued.
  Refresh tokens are stored as they are, without rotation, so a stolen one works until it expires or its owner logs
  out.
- **Rate limits are kept in memory, per IP address.** They reset when the API restarts and wouldn't be shared between
  several API processes. People behind one address share a limit, while an attacker with many addresses gets around
  it.
- **Built for a catalog of this size.** Search is a plain substring match without a full-text index, and likes and
  ratings are counted on every request. A much larger catalog would need full-text search and stored counts.

## Project structure

```
src/
├── accounts/       # registration, login, user groups, profiles and avatars, admin and demo account commands
├── cart/           # shopping cart
├── core/           # settings, security (hashing, JWT), email, file storage, rate limits, pagination
├── database/       # engine, sessions, declarative base
├── movies/         # catalog, likes, ratings, favorites, sample data command
├── orders/         # orders and order history
├── payments/       # Stripe gateway, checkout, webhook, payment history, refunds
├── celery_app.py   # Celery app and its schedule
└── main.py         # FastAPI app, health check, protected docs
migrations/         # Alembic database migrations
commands/           # container entrypoint script
tests/
├── unit/           # logic without a database
├── integration/    # endpoints against a real test database
└── e2e/            # whole user journeys
Caddyfile           # HTTPS reverse proxy for the production server
.github/            # CI and deployment pipeline
```

## About

Built in [20+ pull requests](https://github.com/omerlenko/online-cinema-api/pulls?q=is%3Apr+is%3Amerged), each
describing what changed and why, as the final project of the [Mate Academy](https://mate.academy) Python backend course.
The specification was provided; the design decisions, the infrastructure and the features beyond the specification
are my own.

I wrote the code myself manually, on purpose, using Claude Code as a mentor and reviewer: the goal was to understand
every layer, not just to ship it.

**Oleksandr
Merlenko** · [LinkedIn](https://www.linkedin.com/in/merlenko/) · [s.merlenko@gmail.com](mailto:s.merlenko@gmail.com)
