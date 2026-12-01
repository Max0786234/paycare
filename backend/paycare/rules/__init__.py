"""Deterministic rules engine (stages 4-10). Pure Python: no HTTP, no ORM, no AI.

Input:  CanonicalInvoice + per-field verification levels + a read-only Repository + Policy.
Output: EngineResult (stage results with check results, line matches, decision, reservations).
"""
