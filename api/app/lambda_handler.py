"""AWS Lambda entry point: Mangum turns API Gateway events into requests for the FastAPI app."""

from mangum import Mangum

from app.main import app

handler = Mangum(app, lifespan="off")
