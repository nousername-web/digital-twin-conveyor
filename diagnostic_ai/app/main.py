from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
from app.api.routes import router

app = FastAPI(title="Conveyor 2 Drive — Diagnostic AI API", version="1.0")


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=400,
        content={
            "error_code": "INVALID_REQUEST",
            "message": "Invalid request payload.",
            "details": exc.errors(),
        },
    )


app.include_router(router, prefix="/api/v1")
