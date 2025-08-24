#!/bin/bash
set -e

# Authenticate GitHub CLI
if [ -n "$GH_TOKEN" ]; then
    echo "$GH_TOKEN" | gh auth login --with-token || {
        echo "GitHub authentication failed. Check your GH_TOKEN."
        exit 1
    }
    echo "GitHub CLI authenticated with token."
else
    if ! gh auth status > /dev/null 2>&1; then
        echo "GH_TOKEN not set and GitHub CLI not authenticated. Starting device flow login..."
        gh auth login --device
        echo "GitHub CLI authenticated via device flow."
    else
        echo "GitHub CLI already authenticated."
    fi
fi

# Start copilot-api (default port 8080) in background
echo "Starting copilot-api..."
npx copilot-api start &

# Run the actual project with user arguments
echo "Starting ai-bindgen..."
exec python -m ai_bindgen.main "$@"
