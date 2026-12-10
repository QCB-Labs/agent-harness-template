
Brief76 fix2: test_brief76_delivery two cases failed on brief75, pass after. Evidence scratch-brief76/fail2.txt.

Fix5: test_brief76_identity both race/drain cases failed before, passed after (fail5.txt). Active sweeps defer unhooked steps; drain/recovery allow fallback; durable alias records rebuild real call lookup without a second observation.

Fix6: test_brief76_isolation five cases failed before (fail6.txt), passed after. Missing/null/foreign server_id refuses with audited wrong_server403; copy drops source ingest hashes and issues fresh per-key credentials in CLI result. Existing authenticated HTTP fixtures now supply server_id.
