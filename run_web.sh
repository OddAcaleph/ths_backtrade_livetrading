#!/bin/bash
# Check if streamlit is installed
if ! command -v streamlit &> /dev/null
then
    echo "Streamlit not found. Installing..."
    pip install streamlit
fi

echo "Starting Web UI..."
# Use environment variables to suppress usage stats and prevent writing to ~/.streamlit
export STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
export STREAMLIT_SERVER_HEADLESS=true
export STREAMLIT_CONFIG_FILE="./.streamlit/config.toml"

streamlit run web_ui/app.py --browser.gatherUsageStats=false "$@"
