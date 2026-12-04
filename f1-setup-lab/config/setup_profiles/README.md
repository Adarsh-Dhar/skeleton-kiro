# Setup profiles

One JSON file per car, named `<car>.json`, narrows each setup parameter's simulator-declared range
to the region approved for experimentation. Bounds are in the app units shown in the UI (the same
units as the experiment factors, e.g. `PSI`, `kN/m`, `mm`, `deg`).

```json
{
  "car_id": "sc-cavallo-360",
  "parameters": {
    "tyre_pressure_psi": {"safe_min": 21, "safe_max": 23},
    "suspension": {"safe_min": 30, "safe_max": 80}
  }
}
```

Do not invent values: derive `safe_min`/`safe_max` from the car's stock setup, its declared limits and
a controlled calibration run (baseline plus per-parameter low/high sessions). A profile may also be
saved at runtime via `PUT /api/meta/setup-profiles/{car}`; runtime-saved profiles are stored under the
application data directory and take precedence over the files in this directory.
