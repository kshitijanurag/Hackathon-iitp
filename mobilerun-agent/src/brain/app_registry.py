"""Discovers installed Android apps and maps high-level categories to packages."""

from src.mobile.deep_links import list_installed_packages

KNOWN_CATEGORY_APPS: dict[str, list[tuple[str, str]]] = {
    "messaging": [
        ("com.whatsapp", "WhatsApp"),
        ("org.telegram.messenger", "Telegram"),
        ("com.google.android.apps.messaging", "Messages"),
    ],
    "ride": [
        ("com.ubercab", "Uber"),
        ("com.olacabs.customer", "Ola"),
        ("com.rapido.passenger", "Rapido"),
    ],
    "food": [
        ("com.application.zomato", "Zomato"),
        ("in.swiggy.android", "Swiggy"),
    ],
    "music": [
        ("com.spotify.music", "Spotify"),
        ("com.google.android.apps.youtube.music", "YouTube Music"),
    ],
    "maps": [
        ("com.google.android.apps.maps", "Google Maps"),
    ],
    "payments": [
        ("com.google.android.apps.nbu.paisa.user", "Google Pay"),
        ("com.phonepe.app", "PhonePe"),
        ("net.one97.paytm", "Paytm"),
    ],
}


class AppRegistry:
    """Caches installed apps on the user's phone for zero-app-name intent routing."""

    def __init__(self, device_serial: str | None = None) -> None:
        self.device_serial = device_serial
        self.installed_packages: set[str] = set()
        self.category_defaults: dict[str, tuple[str, str]] = {}

    async def refresh(self) -> dict[str, tuple[str, str]]:
        """Query the phone via ADB and map available categories to installed apps."""
        packages = await list_installed_packages(serial=self.device_serial, third_party_only=False)
        self.installed_packages = set(packages)
        self.category_defaults.clear()

        for category, candidates in KNOWN_CATEGORY_APPS.items():
            for pkg, label in candidates:
                if pkg in self.installed_packages:
                    self.category_defaults[category] = (pkg, label)
                    break

        return self.category_defaults

    def summary_for_prompt(self) -> str:
        """Compact string describing installed category defaults for the LLM compiler."""
        if not self.category_defaults:
            return "No category defaults cached yet; infer standard Android apps (Settings, Phone, Clock, Maps)."
        lines = [f"- {cat}: {label} ({pkg})" for cat, (pkg, label) in self.category_defaults.items()]
        return "\n".join(lines)
