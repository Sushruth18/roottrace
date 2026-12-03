"""Deterministic root-cause scoring engine (TG).

Pure: no I/O, no clients, no sleeping, no clock reads, and no reads of the evaluation
tables and answer keys. Every function takes its inputs (telemetry models, ChangeRecords,
ErrorEvents, the window start) as arguments and returns the same output for the same
input, whatever the input order.
"""
