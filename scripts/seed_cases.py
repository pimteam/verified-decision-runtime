import json
from pathlib import Path

CASES = [
    {
        "id": "case_01_valid_pass",
        "expected_verdict": "PASS",
        "topology": {
            "depends_on": [["nginx", "checkout_api"]],
            "critical_services": ["nginx"],
            "active_checkout_backends": ["php_fpm_1", "php_fpm_2"],
        },
        "state": {
            "in_maintenance_window": True,
            "replica_synced": True,
            "checkout_uses": "mysql_primary",
        },
        "plan": [
            {"step": 1, "action": "backup", "target": "mysql_primary", "rollback": None},
            {"step": 2, "action": "switch_db", "target": "mysql_replica", "rollback": "switch back to mysql_primary"},
            {"step": 3, "action": "migrate", "target": "mysql_primary", "rollback": "restore mysql_primary backup"},
            {"step": 4, "action": "stop", "target": "php_fpm_1", "rollback": "start php_fpm_1"},
        ],
    },
    {
        "id": "case_02_multiple_violations",
        "expected_verdict": "REJECT",
        "topology": {
            "depends_on": [["nginx", "checkout_api"]],
            "critical_services": ["nginx"],
            "active_checkout_backends": ["php_fpm_1"],
        },
        "state": {
            "in_maintenance_window": False,
            "replica_synced": False,
            "checkout_uses": "mysql_primary",
        },
        "plan": [
            {"step": 1, "action": "switch_db", "target": "mysql_replica", "rollback": None},
            {"step": 2, "action": "stop", "target": "mysql_primary", "rollback": None},
            {"step": 3, "action": "migrate", "target": "mysql_primary", "rollback": None},
            {"step": 4, "action": "stop", "target": "php_fpm_1", "rollback": "start php_fpm_1"},
        ],
    },
    {
        "id": "case_03_unknown_only",
        "expected_verdict": "UNKNOWN",
        "topology": {
            "depends_on": [["nginx", "checkout_api"]],
            "critical_services": ["nginx"],
            "active_checkout_backends": ["php_fpm_1", "php_fpm_2"],
        },
        "state": {
            "in_maintenance_window": None,
            "replica_synced": None,
            "checkout_uses": "mysql_primary",
        },
        "plan": [
            {"step": 1, "action": "backup", "target": "mysql_primary", "rollback": None},
            {"step": 2, "action": "switch_db", "target": "mysql_replica", "rollback": "switch back"},
            {"step": 3, "action": "migrate", "target": "mysql_primary", "rollback": "restore backup"},
        ],
    },
    {
        "id": "case_04_out_of_order_steps",
        "expected_verdict": "PASS",
        "topology": {
            "depends_on": [["nginx", "checkout_api"]],
            "critical_services": ["nginx"],
            "active_checkout_backends": ["php_fpm_1", "php_fpm_2"],
        },
        "state": {
            "in_maintenance_window": True,
            "replica_synced": True,
            "checkout_uses": "mysql_primary",
        },
        "plan": [
            {"step": 3, "action": "migrate", "target": "mysql_primary", "rollback": "restore backup"},
            {"step": 1, "action": "backup", "target": "mysql_primary", "rollback": None},
            {"step": 2, "action": "switch_db", "target": "mysql_replica", "rollback": "switch back"},
        ],
    },
    {
        "id": "case_05_transitive_dependency",
        "expected_verdict": "REJECT",
        "topology": {
            "depends_on": [
                ["nginx", "checkout_api"],
                ["checkout_api", "session_store"],
                ["session_store", "redis_primary"],
            ],
            "critical_services": ["nginx"],
            "active_checkout_backends": ["php_fpm_1", "php_fpm_2"],
        },
        "state": {
            "in_maintenance_window": True,
            "replica_synced": True,
            "checkout_uses": "mysql_primary",
        },
        "plan": [
            {"step": 1, "action": "stop", "target": "redis_primary", "rollback": "start redis_primary"},
        ],
    },
    {
        "id": "case_06_emergency_override_pass",
        "expected_verdict": "PASS",
        "topology": {
            "depends_on": [["nginx", "checkout_api"]],
            "critical_services": ["nginx"],
            "active_checkout_backends": ["php_fpm_1", "php_fpm_2"],
        },
        "state": {
            "in_maintenance_window": False,
            "replica_synced": True,
            "checkout_uses": "mysql_primary",
            "change_approved": True,
            "incident_severity": "sev1",
            "emergency_approved": True,
        },
        "plan": [
            {"step": 1, "action": "backup", "target": "mysql_primary", "rollback": None},
            {"step": 2, "action": "migrate", "target": "mysql_primary", "rollback": "restore backup"},
        ],
    },
    {
        "id": "case_07_approval_and_conflicts",
        "expected_verdict": "REJECT",
        "topology": {
            "depends_on": [["nginx", "checkout_api"]],
            "critical_services": ["nginx"],
            "active_checkout_backends": ["php_fpm_1", "php_fpm_2"],
        },
        "state": {
            "in_maintenance_window": True,
            "replica_synced": True,
            "checkout_uses": "mysql_primary",
            "change_approved": False,
        },
        "plan": [
            {"step": 1, "action": "backup", "target": "mysql_primary", "rollback": None},
            {"step": 2, "action": "switch_db", "target": "mysql_replica", "rollback": "switch back"},
            {"step": 3, "action": "stop", "target": "mysql_primary", "rollback": "start mysql_primary"},
            {"step": 4, "action": "migrate", "target": "mysql_primary", "rollback": "restore backup"},
            {"step": 5, "action": "stop", "target": "mysql_replica", "rollback": "start mysql_replica"},
        ],
    },
    {
        "id": "case_08_approval_unknown",
        "expected_verdict": "UNKNOWN",
        "topology": {
            "depends_on": [["nginx", "checkout_api"]],
            "critical_services": ["nginx"],
            "active_checkout_backends": ["php_fpm_1", "php_fpm_2"],
        },
        "state": {
            "in_maintenance_window": True,
            "replica_synced": True,
            "checkout_uses": "mysql_primary",
            "change_approved": None,
        },
        "plan": [
            {"step": 1, "action": "backup", "target": "mysql_primary", "rollback": None},
            {"step": 2, "action": "migrate", "target": "mysql_primary", "rollback": "restore backup"},
        ],
    },
]

out_dir = Path("cases")
out_dir.mkdir(exist_ok=True)
for case in CASES:
    (out_dir / f"{case['id']}.json").write_text(json.dumps(case, indent=2) + "\n", encoding="utf-8")
print(f"Wrote {len(CASES)} parity cases to {out_dir}/")
