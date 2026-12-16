# Intersection and downwash review

The review found an altitude exemption in the previous prototype: separated horizontal envelopes could approach within 10 m when assigned heights differed by at least 5 m. Runtime prediction also ignored a predicted horizontal encounter when vertical separation stayed above 5 m. Neither exemption establishes aerodynamic safety.

The revised policy rejects intersecting convex horizontal envelopes of each launch point and search waypoints, including direct early-RTL lines. The user subsequently requested a 5 ft (1.524 m) horizontal minimum; that configured margin now applies to launch sites, corridor validation and runtime prediction at every height. It is not a validated safe operating separation, and ordinary GPS uncertainty or downwash can exceed this margin. Five-foot altitude layers do not waive this requirement. This is a conservative software policy using the configured margin, not a measured downwash boundary or a spacing recommendation for an untested airframe.

The five-second constant-velocity predictor now flags entry into the horizontal exclusion region regardless of height, using fresh valid navigation from armed aircraft. The existing GCS hold request remains a supervisory interlock. It cannot guarantee avoidance or move already stacked aircraft apart; it depends on communications, position quality and FC response. Stale or invalid positions cannot establish separation. Link loss, wind, obstacle rerouting, native failsafe paths and changed home positions can invalidate a planned envelope. Separate actual launch/landing sites and validated native RTL configuration remain necessary.

Actual aerodynamic clearance depends on the airframes, propellers, loading, wind and flight conditions. No CFD, downwash measurements, position-uncertainty model or physical swarm-flight validation is claimed by these checks. GCS protection is not an onboard distributed avoidance controller.

Reference: Crazyswarm models a vertically elongated exclusion ellipsoid because passing below another rotorcraft requires greater separation than passing beside it: https://crazyswarm.readthedocs.io/en/latest/api.html#pycrazyswarm.crazyflie.Crazyflie.enableCollisionAvoidance

Regression scenarios cover crossing search paths, shared endpoints, early RTL crossings, close parallel corridors at multiple height gaps, changed launch sites, and runtime stacked aircraft. These verify policy enforcement, not aerodynamic performance.
