/**
 * Evidence items exactly as GET /api/evidence returns them for the live INC-0017 (a payment rollout to 1.5.0),
 * a few per type. Metric points are cut to five. Used to check that the Signals columns read the real shapes.
 */
import type { EvidenceItem } from '@/types/api'

export const liveEvidence = [
  {
    "id": "E-C-001",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "change",
    "service": "payment",
    "ts_start": "2026-12-13T12:21:51.794957Z",
    "ts_end": "2026-12-13T12:21:51.794957Z",
    "summary": {
      "at": "2026-12-13T12:21:51Z",
      "data": {
        "to": "shoplite:payment-1.5.0",
        "from": "shoplite:payment-1.4.0",
        "kind": "rollout",
        "commit": "a1b2c3d payment: refactor currency rounding",
        "object": "Deployment/payment",
        "revision": 26
      },
      "text": "Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 26"
    },
    "query": "",
    "source_url": null,
    "verification": "verified"
  },
  {
    "id": "E-K-001",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "k8s_event",
    "service": "payment",
    "ts_start": "2026-12-13T10:40:26Z",
    "ts_end": "2026-12-13T12:22:50Z",
    "summary": {
      "at": "2026-12-13T10:40:26Z",
      "data": {
        "count": 6,
        "object": "Pod/payment-588b8b7b5f-4sftm",
        "last_at": "2026-12-13T12:22:50Z",
        "first_at": "2026-12-13T10:40:26Z",
        "last_message": "Readiness probe failed: Get \"http://10.244.0.22:8000/readyz\": dial tcp 10.244.0.22:8000: connect: connection refused",
        "first_message": "Readiness probe failed: Get \"http://10.244.0.22:8000/readyz\": dial tcp 10.244.0.22:8000: connect: connection refused"
      },
      "text": "Unhealthy on Pod/payment-588b8b7b5f-4sftm, 6 times"
    },
    "query": "",
    "source_url": null,
    "verification": null
  },
  {
    "id": "E-K-002",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "k8s_event",
    "service": "payment",
    "ts_start": "2026-12-13T10:41:01Z",
    "ts_end": "2026-12-13T12:22:24Z",
    "summary": {
      "at": "2026-12-13T10:41:01Z",
      "data": {
        "count": 5,
        "object": "Pod/payment-588b8b7b5f-f7l4v",
        "last_at": "2026-12-13T12:22:24Z",
        "first_at": "2026-12-13T10:41:01Z",
        "last_message": "Readiness probe failed: Get \"http://10.244.0.24:8000/readyz\": dial tcp 10.244.0.24:8000: connect: connection refused",
        "first_message": "Readiness probe failed: Get \"http://10.244.0.24:8000/readyz\": dial tcp 10.244.0.24:8000: connect: connection refused"
      },
      "text": "Unhealthy on Pod/payment-588b8b7b5f-f7l4v, 5 times"
    },
    "query": "",
    "source_url": null,
    "verification": null
  },
  {
    "id": "E-K-003",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "k8s_event",
    "service": "payment",
    "ts_start": "2026-12-13T12:21:58Z",
    "ts_end": "2026-12-13T12:22:16Z",
    "summary": {
      "at": "2026-12-13T12:21:58Z",
      "data": {
        "count": 5,
        "object": "Pod/payment-b85b4687d-xbkm4",
        "last_at": "2026-12-13T12:22:16Z",
        "first_at": "2026-12-13T12:21:58Z",
        "last_message": "Readiness probe failed: Get \"http://10.244.0.26:8000/readyz\": dial tcp 10.244.0.26:8000: connect: connection refused",
        "first_message": "Readiness probe failed: Get \"http://10.244.0.26:8000/readyz\": dial tcp 10.244.0.26:8000: connect: connection refused"
      },
      "text": "Unhealthy on Pod/payment-b85b4687d-xbkm4, 5 times"
    },
    "query": "",
    "source_url": null,
    "verification": null
  },
  {
    "id": "E-L-001",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "log_cluster",
    "service": "gateway",
    "ts_start": "2026-12-13T12:22:23.450407Z",
    "ts_end": "2026-12-13T12:25:33.729671Z",
    "summary": {
      "data": {
        "level": "ERROR",
        "is_new": true,
        "examples": [
          {
            "line": "create_order failed: order: HTTP 502 payment request failed",
            "trace_id": "8e56adc2fa7c0b3ebe17eb7190d16f0d"
          },
          {
            "line": "create_order failed: order: HTTP 502 payment request failed",
            "trace_id": "6a99b4e2ffb2ac089737df7a2f73cbc7"
          }
        ],
        "first_seen": "2026-12-13T12:22:23Z",
        "count_window": 500,
        "count_prior_window": 0
      },
      "text": "New template 'create_order failed: order: HTTP <*> payment request failed'"
    },
    "query": "",
    "source_url": null,
    "verification": null
  },
  {
    "id": "E-L-002",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "log_cluster",
    "service": "order",
    "ts_start": "2026-12-13T12:22:23.442460Z",
    "ts_end": "2026-12-13T12:25:33.724184Z",
    "summary": {
      "data": {
        "level": "ERROR",
        "is_new": true,
        "examples": [
          {
            "line": "payment returned HTTP 500",
            "trace_id": "8e56adc2fa7c0b3ebe17eb7190d16f0d"
          },
          {
            "line": "payment returned HTTP 500",
            "trace_id": "6a99b4e2ffb2ac089737df7a2f73cbc7"
          }
        ],
        "first_seen": "2026-12-13T12:22:23Z",
        "count_window": 500,
        "count_prior_window": 0
      },
      "text": "New template 'payment returned HTTP <*>'"
    },
    "query": "",
    "source_url": null,
    "verification": null
  },
  {
    "id": "E-L-003",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "log_cluster",
    "service": "payment",
    "ts_start": "2026-12-13T12:22:23.439193Z",
    "ts_end": "2026-12-13T12:25:33.722403Z",
    "summary": {
      "data": {
        "level": "ERROR",
        "is_new": true,
        "examples": [
          {
            "line": "Charge failed: rounding error for currency USD",
            "trace_id": "8e56adc2fa7c0b3ebe17eb7190d16f0d"
          },
          {
            "line": "Charge failed: rounding error for currency USD",
            "trace_id": "6a99b4e2ffb2ac089737df7a2f73cbc7"
          }
        ],
        "first_seen": "2026-12-13T12:22:23Z",
        "count_window": 500,
        "count_prior_window": 0
      },
      "text": "New template 'Charge failed: rounding error for currency USD'"
    },
    "query": "",
    "source_url": null,
    "verification": "verified"
  },
  {
    "id": "E-M-001",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "metric",
    "service": "gateway",
    "ts_start": "2026-12-13T12:13:00Z",
    "ts_end": "2026-12-13T12:32:00Z",
    "summary": {
      "data": {
        "z": 44.9251,
        "unit": "ratio",
        "onset": "2026-12-13T12:23:00Z",
        "points": [
          [
            "12:13",
            0.0
          ],
          [
            "12:14",
            0.0
          ],
          [
            "12:15",
            0.0
          ],
          [
            "12:31",
            0.1913
          ],
          [
            "12:32",
            0.1997
          ]
        ],
        "window": {
          "max": 0.2246,
          "mean": 0.1406
        },
        "baseline": {
          "max": 0.0,
          "mean": 0.0
        }
      },
      "text": "gateway 5xx ratio (1m rate)"
    },
    "query": "",
    "source_url": null,
    "verification": null
  },
  {
    "id": "E-M-003",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "metric",
    "service": "payment",
    "ts_start": "2026-12-13T12:13:00Z",
    "ts_end": "2026-12-13T12:32:00Z",
    "summary": {
      "data": {
        "z": 131.3845,
        "unit": "ratio",
        "onset": "2026-12-13T12:23:00Z",
        "points": [
          [
            "12:13",
            0.0
          ],
          [
            "12:14",
            0.0
          ],
          [
            "12:15",
            0.0
          ],
          [
            "12:31",
            0.623
          ],
          [
            "12:32",
            0.6229
          ]
        ],
        "window": {
          "max": 0.6569,
          "mean": 0.4258
        },
        "baseline": {
          "max": 0.0,
          "mean": 0.0
        }
      },
      "text": "payment 5xx ratio (1m rate)"
    },
    "query": "",
    "source_url": null,
    "verification": null
  },
  {
    "id": "E-M-004",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "metric",
    "service": "gateway",
    "ts_start": "2026-12-13T12:45:00Z",
    "ts_end": "2026-12-13T13:04:00Z",
    "summary": {
      "data": {
        "z": 4.017,
        "unit": "ms",
        "points": [
          [
            "12:45",
            187.0968
          ],
          [
            "12:46",
            134.4022
          ],
          [
            "12:47",
            117.6471
          ],
          [
            "13:03",
            96.6216
          ],
          [
            "13:04",
            105.7692
          ]
        ],
        "window": {
          "max": 325.6579,
          "mean": 148.6309
        },
        "baseline": {
          "max": 207.619,
          "mean": 168.9904
        }
      },
      "text": "gateway p95 latency (ms)"
    },
    "query": "",
    "source_url": null,
    "verification": null
  },
  {
    "id": "E-M-016",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "metric",
    "service": "auth",
    "ts_start": "2026-12-13T12:45:00Z",
    "ts_end": "2026-12-13T13:04:00Z",
    "summary": {
      "data": {
        "z": 0.0,
        "unit": "ratio",
        "points": [
          [
            "12:45",
            0.0
          ],
          [
            "12:46",
            0.0
          ],
          [
            "12:47",
            0.0
          ],
          [
            "13:03",
            0.0
          ],
          [
            "13:04",
            0.0
          ]
        ],
        "window": {
          "max": 0.0,
          "mean": 0.0
        },
        "baseline": {
          "max": 0.0,
          "mean": 0.0
        }
      },
      "text": "auth 5xx ratio (1m rate)"
    },
    "query": "",
    "source_url": null,
    "verification": null
  },
  {
    "id": "E-T-001",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "trace",
    "service": "gateway",
    "ts_start": "2026-12-13T12:32:40.245065Z",
    "ts_end": "2026-12-13T12:32:43.619504Z",
    "summary": {
      "at": "2026-12-13T12:32:40Z",
      "data": {
        "kind": "slow",
        "spans": [
          [
            "gateway",
            "GET /api/products",
            200,
            {
              "self_ms": 3.395,
              "version": "3.1.0",
              "duration_ms": 3374.439
            }
          ],
          [
            "catalog",
            "GET /products",
            200,
            {
              "self_ms": 3359.001,
              "version": "2.3.0",
              "duration_ms": 3360.315
            }
          ],
          [
            "catalog",
            "SELECT products",
            "ok",
            {
              "self_ms": 1.314,
              "version": "2.3.0",
              "duration_ms": 1.314
            }
          ]
        ],
        "trace_id": "ffca76e2125543b4de24bfebfdb51d5b"
      },
      "text": "GET /api/products 200 in 3374.44ms; largest self time catalog.GET /products (3359ms)"
    },
    "query": "",
    "source_url": null,
    "verification": null
  },
  {
    "id": "E-T-002",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "trace",
    "service": "gateway",
    "ts_start": "2026-12-13T13:03:40.114373Z",
    "ts_end": "2026-12-13T13:03:40.149768Z",
    "summary": {
      "at": "2026-12-13T13:03:40Z",
      "data": {
        "kind": "error",
        "spans": [
          [
            "gateway",
            "POST /api/orders",
            502,
            {
              "self_ms": 5.183,
              "version": "3.1.0",
              "duration_ms": 35.395
            }
          ],
          [
            "order",
            "POST /orders",
            502,
            {
              "self_ms": 9.891,
              "version": "2.0.1",
              "duration_ms": 24.397
            }
          ],
          [
            "payment",
            "POST /charge",
            500,
            {
              "self_ms": 1.563,
              "version": "1.5.0",
              "duration_ms": 1.563
            }
          ]
        ],
        "trace_id": "0ace836d19bb0148a21b5a878df58b3d"
      },
      "text": "POST /api/orders 502 in 35.395ms; deepest error span is payment.POST /charge"
    },
    "query": "",
    "source_url": null,
    "verification": "verified"
  },
  {
    "id": "E-V-001",
    "investigation_id": "277d1cde-758a-4770-82ef-d2918505b922",
    "type": "version_split",
    "service": "payment",
    "ts_start": "2026-12-13T11:36:00Z",
    "ts_end": "2026-12-13T13:04:00Z",
    "summary": {
      "data": {
        "1.4.0": {
          "requests": 12917,
          "ratio_5xx": 0.0
        },
        "1.5.0": {
          "requests": 11310,
          "ratio_5xx": 0.6087
        }
      },
      "text": "payment requests, 5xx ratio and p95 by pod version"
    },
    "query": "",
    "source_url": null,
    "verification": "verified"
  }
] as unknown as EvidenceItem[]

/** The rank 1 hypothesis's citations on that incident (supporting only; it has no contradicting ones). */
export const liveRank1Supporting = ["E-C-001", "E-L-003", "E-T-002", "E-V-001"] as const
