# ruff: noqa: F401, F403, F405
"""Совместимый фасад общих router helpers и зависимостей."""

import asyncio
import base64
import hashlib
import ipaddress
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.parse
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import bcrypt
from fastapi import Form, Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response as StarletteResponse,
)
from fastapi.templating import Jinja2Templates

from app.client_identity import (
    extract_host_from_addr as _identity_extract_host_from_addr,
    extract_hysteria_sub_token as _identity_extract_hysteria_sub_token,
    hysteria_client_id_matches as _identity_hysteria_client_id_matches,
)
from app.config import settings
from app.database import db
from app.logging_config import get_logger
from app.protocols import protocols
from app.routers._shared.admin import (
    _admin_api_guard,
    _escape_like,
    _safe_csv_cell,
    _serialize_daily_counts,
)
from app.routers._shared.happ_metadata import (
    HAPP_ANNOUNCEMENT,
    HAPP_CHANNEL_URL,
    HAPP_HWID_RE,
    HAPP_REQUEST_TIMEOUT,
    HAPP_UPDATE_INTERVAL,
    _active_server_host_for_connection,
    _clash_headers,
    _clean_happ_device_header,
    _extract_happ_device_headers,
    _happ_body_preamble,
    _happ_blocked_device_uri,
    _happ_device_is_allowed,
    _happ_device_is_blocked,
    _happ_device_limit_uri,
    _happ_headers,
    _happ_profile_title,
    _happ_subscription_announcement,
    _happ_userinfo,
    _happ_userinfo_for_clients,
    _record_happ_device,
    sanitize_header,
)
from app.routers._shared.operations import (
    _cleanup_rate_limits,
    _extract_host_from_addr,
    _extract_hysteria_sub_token,
    _hysteria_client_id_matches,
    _remember_hysteria_client_ip,
    analyze_user_journey,
    check_rate_limit,
    client_activity_sort_key,
    describe_user_action,
    format_log_event,
    parse_hs_time,
    rate_limits,
    send_single_window_notification,
    trigger_xray_sync,
)
from app.routers._shared.subscriptions import (
    _amnezia_endpoint_port,
    _amnezia_server_host,
    _create_happ_deep_link,
    _is_browser_request,
    _is_clash_subscription_client,
    _is_vpn_subscription_client,
    _load_amnezia_config,
    _subscription_expire_ts,
    _subscription_is_active,
    _subscription_url_for_request,
)
from app.routers._shared.user_cleanup import _delete_user_records
from app.security import get_client_ip, login_limiter
from app.server_provisioning import (
    ProvisioningError,
    RETRYABLE_PROVISIONING_STATUSES,
    probe_fingerprint,
    provisioning_manager,
    validate_request,
)
from app.usage_tracker import usage_tracker


logger = get_logger("routers")
templates = Jinja2Templates(directory="templates")
_provision_tasks: set[asyncio.Task] = set()


__all__ = [name for name in globals() if not name.startswith("__")]
