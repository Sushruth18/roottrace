# secrets/

Git-ignored except for this file. `make rbac` writes the two kubeconfigs here:

- `reader.kubeconfig` — `roottrace-reader` (get/list/watch, no Secrets). Mounted into the worker only.
- `executor.kubeconfig` — `roottrace-executor` (patch named Deployments/ConfigMaps). Mounted into the executor only.

Never open these files on screen, in recordings or in a Gemini chat.
