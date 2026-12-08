# Stage 1 remediation ER overlay

The physical [58-table ER diagram](YuktiFlow-2.0-Implemented-ERD.md) remains valid. This overlay describes the relationships and behavior changed by revisions 007 and 008.

- SHG → production reports uses a unique business event key per tenant. Each report still references its original allocation, item, batch and version. Incremental and complete reports use the same allocation lock and cap.
- Work allocation → legacy inspected events or staged production reports. New evidence may enter only one path per allocation.
- Membership → availability → allocation. The agreed allocation terms remain fixed and its history is retained.
- SHG → legacy payments preserves existing member history. New member payout records use the independent collective proposal → item → transaction path.
- SHG → recovery plans → candidates preserves all previous decisions. A new approval is blocked until the replacement service can prove current resource validity and apply actions atomically.
- SHG → member skills, product tasks and quality checks follows the parent relation for read policies. The runtime role is scoped through the authenticated SHG and holds no direct member finance or global worker privileges.

[Verified DDL](postgresql-stage1-remediation-verified.sql)
