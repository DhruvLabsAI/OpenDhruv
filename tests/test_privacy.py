import subprocess
import sys


def test_telemetry_is_off_before_speech_libraries_load():
    code = (
        "import os, sys, apps.api.main; "
        "print(os.environ['ORT_DISABLE_TELEMETRY'], os.environ['HF_HUB_DISABLE_TELEMETRY'], "
        "'onnxruntime' in sys.modules)"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert result.stdout.split() == ["1", "1", "False"]
