
import os
import socket
from pathlib import Path

import certifi
from dotenv import load_dotenv
from pymongo import MongoClient

# Guard against non-ASCII / emoji Windows hostnames causing dnspython's
# Resolver.reset() to fail with IDNAException when resolving mongodb+srv:// URIs.
try:
    socket.gethostname().encode("ascii")
except UnicodeEncodeError:
    _orig_gethostname = socket.gethostname
    socket.gethostname = lambda: "localhost"

# Get the server directory.
BASE_DIR = Path(__file__).resolve().parent

# Locate .env inside server.
ENV_FILE = BASE_DIR / ".env"

# Load environment variables.
load_dotenv(ENV_FILE)

# Read the MongoDB Atlas connection string.
MONGODB_URI = os.getenv("MONGODB_URI")

if not MONGODB_URI:
    raise RuntimeError(
        f"MONGODB_URI was not found in {ENV_FILE}. "
        "Please check your server/.env file (see server/.env.example)."
    )

# Create the MongoDB Atlas client.
client = MongoClient(
    MONGODB_URI,
    tlsCAFile=certifi.where(),
    serverSelectionTimeoutMS=10000,
    connectTimeoutMS=10000,
)

# Select the Eventora database (override with DB_NAME).
db = client[os.getenv("DB_NAME", "eventora")]


def connect_mongodb():
    """Verify the MongoDB Atlas connection and return the database."""
    try:
        client.admin.command("ping")
        print("MongoDB Atlas connected successfully!")
        return db

    except Exception as exc:
        print(
            f"MongoDB connection failed: "
            f"{type(exc).__name__}: {exc}"
        )
        raise