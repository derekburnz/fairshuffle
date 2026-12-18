"""A stand-in for the Windows Run key, so tests never write the real registry."""

from __future__ import annotations


class FakeRegistry:
    def __init__(self, value: str | None = None, refuse: bool = False) -> None:
        self.value = value
        self.refuse = refuse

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
