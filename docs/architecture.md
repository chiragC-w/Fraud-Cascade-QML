# Fraud-Cascade-QML architecture

The Django portal handles analyst actions. The FastAPI service scores transactions using the selected frozen run. This diagram follows a single transaction or one row of a batch through the quantum cascade.

```mermaid
flowchart TD
    Browser[Analyst browser] -->|Single score or CSV| Portal
    subgraph Web["Django portal"]
        Portal[Validate input] --> Jobs[Single request or batch worker]
        Review[Review queue and exports]
        Reports[Comparison and diagnostics]
    end
    Jobs -->|Authenticated loopback HTTP| API
    subgraph Service["FastAPI scoring service"]
        API[Validate transaction] --> Stage[Features and calibrated classical score]
        Stage --> Band{Inside frozen band?}
        Band -->|No| Early[Keep classical score]
        Band -->|Yes| Guard{Drift check passes and slot free?}
        Guard -->|No| Fallback[Use classical score and Stage 1 thresholds]
        Guard -->|Yes| Quantum[Simulated quantum kernel]
        Quantum -->|Timeout or failure| Fallback
        Quantum -->|Success| Combine[Logistic combiner with Stage 1 score]
        Combine --> Cascade[Apply cascade thresholds]
        Early --> Cascade
        Cascade --> Result[Probability, decision and route]
        Fallback --> Result
    end
    Result -->|HTTP response| Jobs
    Review --> Browser
    Reports --> Browser
    subgraph Storage["Persistent storage"]
        Run[(Frozen models and reports)]
        Cases[(Portal SQLite workspace)]
        Cache[(API explanation cache)]
    end
    Offline[Offline training, freeze and evaluation] --> Run
    Run -->|Verified models| API
    Run -->|Saved reports| Reports
    Jobs --> Cases
    Cases <--> Review
    API <--> Cache
```

## Storage and deployment

- **Runs** live under `runs/`. Compose mounts them read-only for both services. Uploads create scoring work and leave the selected model unchanged.
- **Analyst state** includes jobs, cases and review decisions. Compose separates the portal workspace from the API explanation cache. Native processes use a shared desktop SQLite path.
- **Credentials** stay server-side. In Compose, the API initializes a shared key volume and the portal reads it. Only the portal publishes a host port.

The default Compose simulator bypasses frozen inference. The [portal tour](assets/demo.gif) uses a model trained on synthetic data. The [ULB benchmark](benchmarks.md#result-plots) compares separate offline evaluations, including an RBF control. The “Why this score?” panel measures local Stage 1 sensitivity and excludes the final quantum combination.

[Setup](setup.md) · [Routing implementation](../src/serve/registry.py) · [Service configuration](../docker-compose.yml)
