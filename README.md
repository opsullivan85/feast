# feast

Declarative kitchen scheduler. Describe a kitchen (oven, burners, chefs, ...) and dishes
(DAGs of steps with ranges) in YAML; `feast` solves for a schedule with OR-Tools CP-SAT.

    uv run feast solve examples/friendsgiving.yaml
