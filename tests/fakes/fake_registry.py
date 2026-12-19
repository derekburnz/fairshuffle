"""A stand-in for the Windows Run key, so tests never write the real registry."""

from __future__ import annotations


class FakeRegistry:
    def __init__(
        self, value: str | None = None, refuse: bool = False, switched_off: bool = False
    ) -> None:
        self.value = value
        self.refuse = refuse
        self.off_in_windows = switched_off  # the Startup page's own switch

    def read(self) -> str | None:
        return self.value

    def write(self, command: str) -> None:
        if self.refuse:
            raise PermissionError("Access is denied")
        self.value = command

    def delete(self) -> None:
        if self.refuse:
            raise PermissionError("Access is denied")
        self.value = None

    def switched_off(self) -> bool:
        return self.off_in_windows

    def clear_switch(self) -> None:
        if self.refuse:
            raise PermissionError("Access is denied")
        self.off_in_windows = False
