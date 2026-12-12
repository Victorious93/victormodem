import logging, sys, uvicorn
from . import config
from .app import create_app

log = logging.getLogger("victormodem_hub")

def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = config.load()
    try:
        config.validate(cfg)
    except config.ConfigError as e:
        log.error("refusing to start: %s", e)
        sys.exit(2)
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port)

if __name__ == "__main__":
    main()
