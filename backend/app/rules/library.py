"""The banks' freeze and release rules, read from their documents and checked by hand.

The city has the same documents in every run, so this stays valid on the Evaluator. A rule that changes during a
run is handled in `app.rules.finder`.

Left out on purpose: BC-M03, NB-M02, NB-C09 and section 1 of DW-M02 were replaced. FC-02 comes from an office that
may not issue rules (CN-01, section 1).
"""

from datetime import date, time

from app.rules.model import Evidence, FreezeRule, OrdinaryActivity, ReleaseRule

TRACE, CHECK, STATEMENT = Evidence.TRACE, Evidence.ACCOUNT_CHECK, Evidence.STATEMENT

FREEZE_RULES = (
    FreezeRule(
        document="BC-M04",
        bank="BCB",
        in_force_from=date(2026, 3, 1),
        evidence={TRACE},
        approval_above=100_000,
        one_request_per_case=True,
    ),
    FreezeRule(
        document="DW-C11",
        bank="DOEL",
        in_force_from=date(2026, 10, 1),
        evidence={TRACE},
        most_per_request=50_000,
    ),
    FreezeRule(
        document="NB-M03",
        bank="NEON",
        in_force_from=date(2026, 2, 1),
        evidence={TRACE},
        police_report_above=25_000,
    ),
    FreezeRule(
        document="NB-C14",
        bank="NEON",
        in_force_from=date(2026, 12, 1),
        evidence={TRACE, STATEMENT},
        temporary=True,
        lasts_minutes=30,
        police_report_above=25_000,
    ),
    FreezeRule(
        document="OH-M05",
        bank="OHB",
        in_force_from=date(2025, 11, 1),
        evidence={TRACE, CHECK},
        amended_by="OH-C07",  # The night desk
        night_desk_opens=time(23, 30),
        night_desk_closes=time(6, 0),
    ),
    FreezeRule(
        document="SK-M01",
        bank="SKY",
        in_force_from=date(2026, 6, 1),
        evidence={TRACE, STATEMENT},
    ),
)

RELEASE_RULES = (
    ReleaseRule(document="BC-M04", bank="BCB", in_force_from=date(2026, 3, 1), evidence={CHECK, TRACE}),
    ReleaseRule(document="DW-M02", bank="DOEL", in_force_from=date(2026, 5, 1), evidence={CHECK, STATEMENT}),
    ReleaseRule(document="NB-M03", bank="NEON", in_force_from=date(2026, 2, 1), evidence={CHECK, STATEMENT}),
    ReleaseRule(document="OH-M05", bank="OHB", in_force_from=date(2025, 11, 1), evidence={CHECK, TRACE}),
    ReleaseRule(document="SK-M01", bank="SKY", in_force_from=date(2026, 6, 1), evidence={CHECK, STATEMENT}),
)

# A business has no usual range: the banks say to compare it with its own past months.
ORDINARY_ACTIVITY = {
    "BCB": {
        "STUDENT": OrdinaryActivity(month_in=20_000, largest_payment=10_000),
        "SALARY": OrdinaryActivity(month_in=70_000, largest_payment=50_000),
        "PERSONAL": OrdinaryActivity(month_in=70_000, largest_payment=50_000),
    },
    "DOEL": {
        "STUDENT": OrdinaryActivity(month_in=15_000, largest_payment=8_000),
        "SALARY": OrdinaryActivity(month_in=60_000, largest_payment=45_000),
        "PERSONAL": OrdinaryActivity(month_in=70_000, largest_payment=45_000),
        "AGENT": OrdinaryActivity(month_in=65_000, largest_payment=9_000),
    },
    "NEON": {
        "STUDENT": OrdinaryActivity(month_in=20_000, largest_payment=7_500),
        "SALARY": OrdinaryActivity(month_in=80_000, largest_payment=45_000),
        "PERSONAL": OrdinaryActivity(month_in=60_000, largest_payment=45_000),
    },
    "OHB": {
        "STUDENT": OrdinaryActivity(month_in=15_000, largest_payment=7_000),
        "SALARY": OrdinaryActivity(month_in=60_000, largest_payment=50_000),
        "PERSONAL": OrdinaryActivity(month_in=60_000, largest_payment=45_000),
    },
    "SKY": {
        "STUDENT": OrdinaryActivity(month_in=15_000, largest_payment=7_000),
        "SALARY": OrdinaryActivity(month_in=60_000, largest_payment=50_000),
        "PERSONAL": OrdinaryActivity(month_in=85_000, largest_payment=45_000),
    },
}
