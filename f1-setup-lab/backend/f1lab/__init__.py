"""F1 SETUP LAB: an application built on the TRIALFORGE SDK.

All experiment machinery comes from ``trialforge``; the app's only production simulation source is the Speed Dreams
open-source racing simulator (``f1lab.adapters.speed_dreams``). Speed Dreams is not Formula 1 and its results describe
the simulator's model only. The invented synthetic vehicle model (``f1lab.adapters.vehicle_model``) and its adapter
remain only as deterministic fakes for the test suite; they are never selectable through the API.

The application is not affiliated with Formula 1 or any team.
"""

__version__ = "3.0.0"
