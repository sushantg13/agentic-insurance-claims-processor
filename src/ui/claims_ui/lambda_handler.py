"""The portal API's Lambda entry point: API Gateway's HTTP API events, served by the FastAPI app.

Mangum turns each event into an ASGI request and keeps the event in the request's scope, which is
where auth.caller finds the token claims API Gateway has already checked.
"""

from mangum import Mangum

from claims_ui.app import app

handler = Mangum(app(), lifespan="off")
