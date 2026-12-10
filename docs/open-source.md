# Open source and external code

The test paper asks which open-sourced libraries and code were used. Nothing was copied
into this repository; everything below is declared dependencies pulled from package
registries at build time (see the `requirements.txt` files and the Dockerfiles).

## Python dependencies

| Library | Used for | License |
|---|---|---|
| FastAPI | both services' REST layer | MIT |
| uvicorn | ASGI server | BSD-3-Clause |
| SQLAlchemy 2.0 | ORM and database access | MIT |
| psycopg 3 | postgres driver for SQLAlchemy | LGPL-3.0 |
| httpx | CDMS -> Vietful HTTP client | BSD-3-Clause |
| openpyxl | Excel upload parsing | MIT |
| Faker | seed data generation in the Vietful emulator | MIT |
| APScheduler 3.x | scheduled poll interval | MIT |
| pydantic v2 | request/response models | MIT |
| python-multipart | multipart file uploads | Apache-2.0 |

## Docker images

| Image | Used for | License |
|---|---|---|
| postgres:16-alpine | database | PostgreSQL License |
| python:3.12-slim | base image for both services | PSF-2.0 |

## External specifications consulted

- The Vietful emulator's request/response shapes (ProductDto, ExtPagedList, query parameter
  names, webhook subscriber endpoint) were modeled from Vietful's published OpenAPI
  document at `https://ext.stg.vnfai.com/doc/index.html` (swagger.json behind it). No Vietful
  source code was available or used.

## Code taken from elsewhere

- The async concurrency-check pattern (semaphore-bounded concurrency, replayed eventIds)
  is original to this repository.
- No third-party code snippets were copied into the services. The only "borrowed" logic is
  the API contract described above.