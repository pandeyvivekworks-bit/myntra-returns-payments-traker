# R14.1 PostgreSQL startup hotfix

Requires R14. Bounded startup retry for transient PostgreSQL connection rejection (including recovery state), with a 5-second connection timeout per host/address. Maximum 8 attempts, 60-second retry window; an in-flight connection attempt may extend that window. Permanent authentication/storage errors are not retried. No data or schema changes. Does not repair PostgreSQL recovery or disk exhaustion. Check PostgreSQL readiness and volume separately. 67 local automated tests passed; live PostgreSQL and Windows installer not tested.
