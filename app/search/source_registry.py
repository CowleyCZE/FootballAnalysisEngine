from __future__ import annotations

import logging
import os
from urllib.parse import urlparse
import yaml

logger = logging.getLogger(__name__)


class SearchSourceRegistry:
    DEFAULT_AUTHORITY = 0.2

    # Vícedílné veřejné přípony, kde základní doména není poslední dva labely
    # (blog.example.co.uk i news.example.co.uk jsou tentýž vydavatel example.co.uk).
    MULTI_PART_SUFFIXES = frozenset({"co.uk", "org.uk", "ac.uk", "gov.uk", "com.au", "co.jp", "co.nz", "com.br"})

    def __init__(self, config_path: str = "config/source_registry.yaml"):
        self.config_path = config_path
        self._source_types = {
            "official_club": 1.0,
            "official_league": 1.0,
            "statistical_provider": 0.9,
            "major_news": 0.8,
            "aggregator": 0.5,
            "unknown": 0.2,
        }
        self._domains = {}
        self.load_config(config_path)

    def load_config(self, config_path: str) -> None:
        if not os.path.exists(config_path):
            logger.warning("SourceRegistry YAML file not found: %s. Using default fallback configuration.", config_path)
            return
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}

            st = data.get("source_types", {})
            for name, cfg in st.items():
                if isinstance(cfg, dict) and "authority" in cfg:
                    self._source_types[name] = float(cfg["authority"])

            doms = data.get("domains", {})
            for domain, cfg in doms.items():
                if isinstance(cfg, dict):
                    self._domains[domain.lower()] = cfg.get("type", "unknown")
                elif isinstance(cfg, str):
                    self._domains[domain.lower()] = cfg
        except Exception as exc:
            logger.error("Failed to parse SourceRegistry configuration YAML at %s: %s", config_path, exc, exc_info=True)

    @property
    def DOMAINS(self) -> dict[str, str]:
        return self._domains

    @property
    def SOURCE_TYPES(self) -> dict[str, float]:
        return self._source_types

    def get_domain(self, url: str) -> str:
        try:
            domain = urlparse(url).netloc.lower()
        except Exception:
            return ""

        if domain.startswith("www."):
            domain = domain[4:]

        return domain

    def get_source_type(self, url: str) -> str:
        domain = self.get_domain(url)

        if domain in self._domains:
            return self._domains[domain]

        # Subdomény registrované domény (sport.idnes.cz → idnes.cz), nejdelší shoda připona
        parts = domain.split(".")
        for i in range(1, len(parts) - 1):
            parent = ".".join(parts[i:])
            if parent in self._domains:
                return self._domains[parent]

        return "unknown"

    def _registered_domain_for(self, domain: str) -> str:
        """Registrovaná doména přesně nebo jako nejdelší vyhovující přípona; '' když nic."""
        if not domain:
            return ""
        if domain in self._domains:
            return domain
        parts = domain.split(".")
        for i in range(1, len(parts) - 1):
            parent = ".".join(parts[i:])
            if parent in self._domains:
                return parent
        return ""

    def _base_domain(self, domain: str) -> str:
        """Základní (registrable) doména pro neznámé hosty; hlídá vícedílné přípony."""
        if not domain:
            return ""
        parts = domain.split(".")
        if len(parts) >= 3 and ".".join(parts[-2:]) in self.MULTI_PART_SUFFIXES:
            return ".".join(parts[-3:])
        return ".".join(parts[-2:])

    def get_publisher_id(self, url: str) -> str:
        """Stabilní identita vydavatele pro kontroly nezávislosti zdrojů (TODO bod 6).

        Subdoména registrované domény se normalizuje na registrovanou doménu
        (sport.idnes.cz → idnes.cz). U neznámých zdrojů se použije základní
        doména, aby dva hosty téhož vydavatele neprošly jako dva nezávislé
        důkazy jen kvůli jiné subdoméně. Obsahová kontrola týmu zůstává
        zachována v SearchEngine – registr sám nerozhoduje o relevanci dokumentu.
        """
        domain = self.get_domain(url)
        registered = self._registered_domain_for(domain)
        if registered:
            return registered
        return self._base_domain(domain)

    def get_authority(self, url: str) -> float:
        source_type = self.get_source_type(url)
        return self._source_types.get(
            source_type,
            self.DEFAULT_AUTHORITY,
        )

    def get_info(self, url: str) -> dict:
        domain = self.get_domain(url)
        source_type = self.get_source_type(url)
        authority = self._source_types.get(
            source_type,
            self.DEFAULT_AUTHORITY,
        )

        return {
            "domain": domain,
            "source_type": source_type,
            "authority": authority,
        }
