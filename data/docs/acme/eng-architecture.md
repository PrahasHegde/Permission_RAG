---
doc_id: acme-eng-architecture
title: Payments Platform Architecture
classification: internal
allowed_roles: [engineer, executive]
---
# Payments Platform Architecture

## Overview
The payments service is a Go application backed by PostgreSQL 16 running in a primary/replica pair in us-east-1, with an asynchronous replica in us-west-2.

## Failover
If the primary database becomes unhealthy for more than 30 seconds, Patroni promotes the us-east-1 replica automatically. Cross-region failover to us-west-2 is manual and requires approval from the on-call incident commander. Expected RPO is under 5 seconds; RTO is 15 minutes for cross-region.

## On-call
Incidents are declared in the #inc-bridge channel. The payments on-call rotation is weekly, handing over on Mondays at 10:00 UTC.
