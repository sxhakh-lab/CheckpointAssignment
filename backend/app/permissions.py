"""Who may do what. The UI mirrors these rules in frontend/src/permissions.js."""
from dataclasses import dataclass

from .errors import Forbidden

MANAGER, DEVELOPER, PRODUCT_USER = ROLES = ("manager", "developer", "product_user")


@dataclass(frozen=True)
class User:
    username: str
    name: str
    roles: frozenset[str]  # a user with several roles may do what any of them allows

    def check_can_view(self) -> None:
        if not self.roles.intersection(ROLES):
            raise Forbidden("You have no role in this service. Ask an administrator for one.")

    def check_can_edit_flags(self) -> None:
        """Create, edit and delete flags."""
        if DEVELOPER not in self.roles:
            raise Forbidden("Only a developer can create, edit or delete flags.")

    def check_can_manage_settings(self) -> None:
        """Add and delete environments and regions."""
        if MANAGER not in self.roles:
            raise Forbidden("Only a manager can add or delete environments and regions.")

    def check_can_change(self) -> None:
        """Change a flag's state in an environment. In prod the resulting status matters too."""
        if not self.roles.intersection((DEVELOPER, MANAGER)):
            raise Forbidden("Only a developer or a manager can change flags.")

    def check_can_set(self, env: str, resulting_status: str) -> None:
        """Any prod change that leaves the flag on, for all or some tenants, needs a manager."""
        self.check_can_change()
        if env == "prod" and resulting_status != "OFF" and MANAGER not in self.roles:
            raise Forbidden("Only a manager can turn a flag on in prod, or change it while it is on.")
