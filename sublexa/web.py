"""The HTTP side: nginx forwards https://<your server>/alexa here."""

import logging
import warnings

from ask_sdk_runtime.exceptions import AskSdkException
from ask_sdk_webservice_support.verifier import VerificationException
from ask_sdk_webservice_support.webservice_handler import WebserviceSkillHandler
from flask import Flask, jsonify, request

from . import config as config_module
from .handlers import build_skill
from .library import Library
from .playqueue import QueueStore

log = logging.getLogger(__name__)

# ask-sdk-webservice-support reads cryptography's naive-datetime certificate dates. That works with
# the pinned cryptography; if an upgrade removes them, signature checks fail and the tests catch it.
warnings.filterwarnings("ignore", message="Properties that return a na", module="ask_sdk_webservice_support")


def create_app(config=None, library=None, store=None) -> Flask:
    config = config or config_module.load()
    logging.basicConfig(level=config.log_level, format="%(levelname)s %(name)s: %(message)s")
    library = library or Library(config)
    store = store or QueueStore(config.state_dir)
    skill = build_skill(library, store, config.skill_id)
    handler = WebserviceSkillHandler(
        skill, verify_signature=config.verify_requests, verify_timestamp=config.verify_requests)
    if not config.verify_requests:
        log.warning("ALEXA_VERIFY_REQUESTS=false: accepting requests that aren't signed by Amazon")

    app = Flask(__name__)

    @app.post("/alexa")
    def alexa():
        try:
            response = handler.verify_request_and_dispatch(
                http_request_headers=dict(request.headers),
                http_request_body=request.get_data(as_text=True))
        except VerificationException as e:
            log.warning("rejected request from %s: %s",
                        request.headers.get("X-Real-IP", request.remote_addr), e)
            return jsonify(error="request verification failed"), 400
        except AskSdkException as e:
            if "Skill ID" not in str(e):
                raise
            log.warning("rejected request for another skill from %s",
                        request.headers.get("X-Real-IP", request.remote_addr))
            return jsonify(error="wrong skill"), 400
        return jsonify(response)

    @app.get("/alexa/health")
    def health():
        try:
            ok = library.ping()
        except Exception as e:
            log.warning("health check: Airsonic unreachable: %s", e)
            ok = False
        return jsonify(airsonic=ok), (200 if ok else 503)

    return app
