"""Start the local API together with its real, embedded compute worker."""
import argparse

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="MedRecon local API and compute queue")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    print("MedRecon: starting the API and one local compute worker; Redis is not used.")
    uvicorn.run("backend.app.main:app", host=args.host, port=args.port, workers=1)


if __name__ == "__main__":
    main()
