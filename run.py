from app.main import app
from app.config import APP_HOST, APP_PORT
import uvicorn

if __name__ == "__main__":
    uvicorn.run(app, host=APP_HOST, port=APP_PORT, reload=False)
