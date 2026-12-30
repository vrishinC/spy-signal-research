# Installation

For the deployed Mac, follow [managed operations](DEPLOYMENT.md). These instructions apply to a fresh development checkout.

Use macOS or Linux with Python 3.13, Git and Make. From the checkout root run

```sh
make setup
make check
make test
make demo OUT=runs/first_demo
make dashboard OUT=runs/first_demo
```

Select a new output directory for each experiment. The dashboard command assumes localhost port 8501 is free. Check an existing service before starting another. Run the UI in a terminal and use Control-C to stop it. On macOS, LightGBM may need the OpenMP runtime. The verified machine already provided it. The locked environment includes all original application dependencies. requirements-dev.txt also pins Ruff and mypy.

The demo generates deterministic synthetic inputs and needs no brokerage credentials. Provider checks are separate. See [MCP integrations](MCP_INTEGRATIONS.md) before collecting any data. Keep secrets out of the workspace and use authorized, licensed inputs only. Scripts run from this checkout, which contains configs, models and reports alongside Python sources.
