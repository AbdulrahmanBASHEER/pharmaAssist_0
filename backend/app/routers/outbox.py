"""Where the mail script (deploy/google-mail.gs) collects the email it was called for. Each one is there for the seconds
the call takes, under a random name, and can be taken once."""

from fastapi import APIRouter, HTTPException, status

from ..services import mailer

router = APIRouter(prefix="/api/outbox", include_in_schema=False)


@router.get("/{name}")
def collect(name: str):
    message = mailer.OUTBOX.pop(name, None)
    if message is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return message
