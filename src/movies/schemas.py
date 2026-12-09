from decimal import Decimal
from enum import Enum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, Field

from src.core.schemas import SortOrderEnum, Id, MAX_INTEGER
from src.movies.models import ReactionEnum

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]

Year = Annotated[int, Field(ge=1895, le=2100)]
Time = Annotated[int, Field(ge=1, le=600)]
Imdb = Annotated[float, Field(ge=0, le=10)]
Votes = Annotated[int, Field(ge=0, le=MAX_INTEGER)]
MetaScore = Annotated[float, Field(ge=0, le=100)]
Price = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]
Score = Annotated[int, Field(ge=1, le=10)]


class NameCreateSchema(BaseModel):
    name: Name


class NameDetailSchema(BaseModel):
    id: int
    name: str

    model_config = ConfigDict(from_attributes=True)


class GenreWithCountSchema(NameDetailSchema):
    movie_count: int


class MovieBaseSchema(BaseModel):
    name: Name
    year: Year
    time: Time
    imdb: Imdb
    votes: Votes
    meta_score: MetaScore | None = None
    gross: float | None = None
    description: str
    price: Price


class MovieSeedSchema(MovieBaseSchema):
    certification: Name
    genres: list[Name]
    stars: list[Name]
    directors: list[Name]


class MovieCreateSchema(MovieBaseSchema):
    certification_id: Id
    genre_ids: list[Id]
    star_ids: list[Id]
    director_ids: list[Id]


class MovieUpdateSchema(BaseModel):
    name: Name | None = None
    year: Year | None = None
    time: Time | None = None
    imdb: Imdb | None = None
    votes: Votes | None = None
    meta_score: MetaScore | None = None
    gross: float | None = None
    description: str | None = None
    price: Price | None = None

    certification_id: Id | None = None
    genre_ids: list[Id] | None = None
    star_ids: list[Id] | None = None
    director_ids: list[Id] | None = None


class MovieDetailSchema(BaseModel):
    id: int
    uuid: UUID
    name: str
    year: int
    time: int
    imdb: float
    votes: int
    meta_score: float | None = None
    gross: float | None = None
    description: str
    price: Decimal

    likes: int
    dislikes: int
    average_rating: float | None
    rating_count: int

    certification: NameDetailSchema
    genres: list[NameDetailSchema]
    stars: list[NameDetailSchema]
    directors: list[NameDetailSchema]

    model_config = ConfigDict(from_attributes=True)


class MovieListItemSchema(BaseModel):
    id: int
    name: str
    year: int
    time: int
    imdb: float
    votes: int
    meta_score: float | None = None
    gross: float | None = None
    price: Decimal

    likes: int
    dislikes: int
    average_rating: float | None
    rating_count: int

    certification: NameDetailSchema
    genres: list[NameDetailSchema]

    model_config = ConfigDict(from_attributes=True)


class MovieSortField(str, Enum):
    ID = "id"
    NAME = "name"
    YEAR = "year"
    TIME = "time"
    IMDB = "imdb"
    VOTES = "votes"
    META_SCORE = "meta_score"
    GROSS = "gross"
    PRICE = "price"
    LIKES = "likes"
    RATING = "rating"


class MovieQueryParameters(BaseModel):
    year_from: Year | None = None
    year_to: Year | None = None
    min_imdb: float | None = Field(default=None, ge=0, le=10)
    min_meta_score: float | None = Field(default=None, ge=0, le=100)
    genre_id: Id | None = None

    search: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None
    ) = None

    sort_by: MovieSortField = MovieSortField.ID
    sort_order: SortOrderEnum = SortOrderEnum.ASC


class MovieReactionRequestSchema(BaseModel):
    reaction: ReactionEnum


class MovieReactionResponseSchema(BaseModel):
    reaction: ReactionEnum | None = None

    model_config = ConfigDict(from_attributes=True)


class MovieReactionStatsSchema(BaseModel):
    likes: int
    dislikes: int


class MovieRatingRequestSchema(BaseModel):
    score: Score


class MovieRatingResponseSchema(BaseModel):
    score: int | None = None

    model_config = ConfigDict(from_attributes=True)


class MovieRatingStatsSchema(BaseModel):
    average_rating: float | None
    rating_count: int


class MovieFavoriteResponseSchema(BaseModel):
    is_favorite: bool
