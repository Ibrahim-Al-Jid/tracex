"""Intake, in the part that can be built before the routes: the document checks and the contract.

Each module here is a service with no route above it. What they share is the rule that the bytes are the record: a
contract is stored and returned exactly as it was accepted.
"""
