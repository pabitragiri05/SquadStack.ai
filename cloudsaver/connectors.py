"""Data source connectors with an Azure-ready abstraction.

Currently implements ``CSVConnector`` for local/uploaded exports. Also defines
``MicrosoftGraphConnector`` and ``AzureCostManagementConnector`` blueprints
showing how identical normalized DataFrames plug in from live Azure tenants.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import Path
from typing import Protocol

import pandas as pd


class DataSourceConnector(Protocol):
    """Protocol for ingesting user licences and cloud resource telemetry."""

    source_name: str

    def load_users_and_licences(self) -> pd.DataFrame:
        """Return a normalized DataFrame of M365 users, SKUs, and sign-in telemetry."""
        ...

    def load_cloud_resources(self) -> pd.DataFrame:
        """Return a normalized DataFrame of Azure compute, storage, and network resources."""
        ...


@dataclass
class CSVConnector:
    """Ingests user licence and cloud resource datasets from CSV file paths or uploads."""

    users_source: Path | str | BytesIO | StringIO
    cloud_source: Path | str | BytesIO | StringIO
    source_name: str = "CSV Upload"

    @staticmethod
    def _read_csv(source: Path | str | BytesIO | StringIO) -> pd.DataFrame:
        if hasattr(source, "seek"):
            source.seek(0)
        return pd.read_csv(source)

    def load_users_and_licences(self) -> pd.DataFrame:
        return self._read_csv(self.users_source)

    def load_cloud_resources(self) -> pd.DataFrame:
        return self._read_csv(self.cloud_source)


class MicrosoftGraphConnector:
    """Azure-ready blueprint for pulling live M365 licence & sign-in data via Microsoft Graph.

    Target endpoints:
    - ``GET https://graph.microsoft.com/v1.0/users?$select=id,displayName,mail,department,jobTitle,accountEnabled,signInActivity``
    - ``GET https://graph.microsoft.com/v1.0/subscribedSkus``
    - ``GET https://graph.microsoft.com/v1.0/reports/getM365AppUserDetail(period='D90')``
    """

    source_name: str = "Microsoft Graph API (Blueprint)"

    def __init__(self, tenant_id: str = "", client_id: str = "", client_secret: str = "") -> None:
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.client_secret = client_secret

    def load_users_and_licences(self) -> pd.DataFrame:
        raise NotImplementedError(
            "MicrosoftGraphConnector is an Azure-ready integration stub. "
            "Configure Azure AD app credentials (User.Read.All, AuditLog.Read.All, Reports.Read.All) "
            "or use CSVConnector for offline/demo audits."
        )


class AzureCostManagementConnector:
    """Azure-ready blueprint for pulling live Azure VM/Disk/IP metrics and monthly amortized costs.

    Target endpoints:
    - Azure Cost Management Query API: ``POST /subscriptions/{id}/providers/Microsoft.CostManagement/query``
    - Azure Monitor Metrics API: ``Percentage CPU`` (30-day avg & max)
    - Azure Resource Graph: ``Resources | where type in~ ('microsoft.compute/virtualmachines','microsoft.compute/disks','microsoft.network/publicipaddresses')``
    """

    source_name: str = "Azure Cost Management + Monitor (Blueprint)"

    def __init__(self, subscription_id: str = "") -> None:
        self.subscription_id = subscription_id

    def load_cloud_resources(self) -> pd.DataFrame:
        raise NotImplementedError(
            "AzureCostManagementConnector is an Azure-ready integration stub. "
            "Authenticate via DefaultAzureCredential (Cost Management Reader + Monitoring Reader) "
            "or use CSVConnector for offline/demo audits."
        )
