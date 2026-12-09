from fastapi import FastAPI

app = FastAPI(title="Sales Intelligence Automator")


@app.get("/health")
def health():
    return {"status": "ok"}