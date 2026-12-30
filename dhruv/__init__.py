"""Dhruv, a self-hosted voice assistant."""

import os

# Set before any speech library loads. ONNX Runtime reports usage to Microsoft and the
# Hugging Face downloader reports to Hugging Face unless told not to.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
