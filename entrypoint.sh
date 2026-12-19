#!/bin/sh
# Entry point for the GitHub Action. Without a Gemini key the agent still runs PMD.
set -e
ARGS="--max-comments ${INPUT_MAX_COMMENTS:-25}"
if [ -z "$GEMINI_API_KEY" ] || [ "${INPUT_NO_LLM:-false}" = "true" ]; then
  echo "No GEMINI_API_KEY (or no-llm set): running PMD only."
  ARGS="$ARGS --no-llm"
fi
exec python -m reviewer $ARGS "$@"
