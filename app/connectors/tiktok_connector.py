from .base import BaseConnector, ConnectorResult


class PlaceholderConnector(BaseConnector):
    """Conector reservado para integración oficial por API.

    Este MVP usa importación manual JSON/CSV para no depender de tokens ni permisos.
    """

    def extract(self, url: str) -> ConnectorResult:
        return ConnectorResult({"url": url, "comments": [], "metrics": {}, "status": "not_configured"})
