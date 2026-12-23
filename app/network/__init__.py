"""
LISETH Intelligence Network — Distributed multi-device private AI platform.
Exports core classes and the lazy-initialized `intelligence_network` singleton.
"""
from app.network.distributed import DistributedAgentNetwork, ResourceManager
from app.network.hub import IntelligenceNetwork, intelligence_network
from app.network.security import (
    ALL_PERMISSIONS,
    NODE_MODES,
    NODE_TYPES,
    PROTOCOL_VERSION,
    NetworkSecurityManager,
    NodeIdentity,
)
from app.network.store import NetworkStore
from app.network.sync import UniversalSyncEngine, WorkspaceManager
from app.network.transfer import SecureFileTransferManager
from app.network.transport import (
    HttpPrivateNetworkTransport,
    LocalLoopbackTransport,
    RelayNotConfiguredError,
    RelayTransportAdapter,
    TransportAdapter,
    TransportRegistry,
)

__all__ = [
    "ALL_PERMISSIONS",
    "DistributedAgentNetwork",
    "HttpPrivateNetworkTransport",
    "IntelligenceNetwork",
    "LocalLoopbackTransport",
    "NODE_MODES",
    "NODE_TYPES",
    "NetworkSecurityManager",
    "NetworkStore",
    "NodeIdentity",
    "PROTOCOL_VERSION",
    "RelayNotConfiguredError",
    "RelayTransportAdapter",
    "ResourceManager",
    "SecureFileTransferManager",
    "TransportAdapter",
    "TransportRegistry",
    "UniversalSyncEngine",
    "WorkspaceManager",
    "intelligence_network",
]
