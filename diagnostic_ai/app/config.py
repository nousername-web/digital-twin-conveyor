import os
from dotenv import load_dotenv
load_dotenv()

ASSET_ID = "conveyor2_drive"
SIGNAL_COLUMNS = ["motor_temp", "vibration_rms", "motor_current", "belt_speed", "throughput"]
SIGNAL_UNITS = {"motor_temp": "°C", "vibration_rms": "mm/s RMS", "motor_current": "A", "belt_speed": "m/s", "throughput": "units/min"}
BASELINES = {"motor_temp": 55.0, "vibration_rms": 1.8, "motor_current": 4.5, "belt_speed": 0.50, "throughput": 120.0}
NOISE_STD = {"motor_temp": 0.3, "vibration_rms": 0.08, "motor_current": 0.08, "belt_speed": 0.005, "throughput": 1.5}
WINDOW_MINUTES = 5
SAMPLING_INTERVAL_SECONDS = 1
MAX_MISSING_RATIO = 0.05
MAX_GAP_SECONDS = 5
MAX_AGE_SECONDS = int(os.getenv("MAX_AGE_SECONDS", "120"))
CRITICAL_SIGNALS = ["motor_temp", "vibration_rms"]
INFLUX_URL = os.getenv("INFLUX_URL", "")
INFLUX_TOKEN = os.getenv("INFLUX_TOKEN", "")
INFLUX_ORG = os.getenv("INFLUX_ORG", "")
INFLUX_BUCKET = os.getenv("INFLUX_BUCKET", "digital_twin")
INFLUX_MEASUREMENT = os.getenv("INFLUX_MEASUREMENT", "conveyor_telemetry")
INFLUX_LINE_TAG = os.getenv("INFLUX_LINE_TAG", "line1")
INFLUX_ASSET_TAG = os.getenv("INFLUX_ASSET_TAG", "conveyor2_drive")
RAG_ENDPOINT_URL = os.getenv("RAG_ENDPOINT_URL", "")
RAG_TIMEOUT_SECONDS = float(os.getenv("RAG_TIMEOUT_SECONDS", "10.0"))
RAG_TOP_K = int(os.getenv("RAG_TOP_K", "3"))

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen2.5:7b-instruct")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:11434")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.1"))
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "30.0"))
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "1"))
PROMPT_VERSION = "v1.1"

# Mapping from Role A InfluxDB field names to canonical diagnostic signal names.
# sim_time_s and fault_event are deliberately excluded.
INFLUX_FIELD_MAP = {
    "motor_temp": "motor_temp",
    "vibration_rms": "vibration_rms",
    "motor_current": "motor_current",
    "belt_speed": "belt_speed",
    "throughput": "throughput",
}
