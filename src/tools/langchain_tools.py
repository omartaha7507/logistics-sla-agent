"""
LangChain-facing wrappers around the framework-agnostic functions in
mock_tools.py. Kept separate so mock_tools.py has no LangGraph/LangChain
dependency at all -- it's pure Python and easy to unit test on its own
(see the test run in the project chat). This file is just the adapter.
"""

from langchain_core.tools import tool

from . import mock_tools as _impl


@tool
def check_carrier_status(shipment_id: str) -> str:
    """Query the carrier's tracking system for the latest operational status
    of a shipment (delays, holds, exceptions reported by the carrier itself)."""
    return _impl.check_carrier_status(shipment_id)


@tool
def check_weather_delays(shipment_id: str) -> str:
    """Check for weather events currently disrupting ground/air transport in
    the shipment's destination region."""
    return _impl.check_weather_delays(shipment_id)


@tool
def check_customs_status(shipment_id: str) -> str:
    """Check whether an international shipment is held in customs clearance,
    and why."""
    return _impl.check_customs_status(shipment_id)


@tool
def check_route_history(shipment_id: str) -> str:
    """Look up historical average transit time for this shipment's specific
    origin-destination-carrier combination, to tell a one-off delay apart
    from a chronically slow route."""
    return _impl.check_route_history(shipment_id)


@tool
def check_warehouse_capacity(shipment_id: str) -> str:
    """Check current processing backlog / capacity utilization at the
    shipment's destination warehouse."""
    return _impl.check_warehouse_capacity(shipment_id)


INVESTIGATION_TOOLS = [
    check_carrier_status,
    check_weather_delays,
    check_customs_status,
    check_route_history,
    check_warehouse_capacity,
]
