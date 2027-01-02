"""The request format of the model this study runs on."""

import gemini_format
import responses_format
from settings import AGENT_MODEL


FORMAT = {"responses": responses_format, "gemini": gemini_format}[AGENT_MODEL.format]
