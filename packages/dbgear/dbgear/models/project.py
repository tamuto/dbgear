# from importlib import import_module
import os

import pydantic
import yaml

from .base import BaseSchema
from .schema import SchemaManager
from .environ import EnvironManager
from .option import Options
from ..utils.fileio import save_model


class Project(BaseSchema):
    folder: str = pydantic.Field(exclude=True)
    project_name: str
    description: str
    options: Options = pydantic.Field(default_factory=Options)
    # Location of the schema file as written in project.yaml (key: ``schema``).
    # Kept as-is so that save() writes back the original string.
    schema_file: str | None = pydantic.Field(default=None, alias='schema')

    _schemas: SchemaManager | None = None

    @classmethod
    def load(cls, folder: str):
        with open(f'{folder}/project.yaml', 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f)
        mgr = cls(
            folder=folder,
            **data
        )
        return mgr

    def save(self) -> None:
        with open(f'{self.folder}/project.yaml', 'w', encoding='utf-8') as f:
            save_model(self, f)

    @property
    def schema_path(self) -> str:
        """Path of the schema file to read.

        Without ``schema`` in project.yaml, this is ``<folder>/schema.yaml``.
        A relative ``schema`` is resolved from the project folder (not the
        current directory); an absolute one is used as is.
        """
        if self.schema_file is None:
            return os.path.join(self.folder, 'schema.yaml')
        if os.path.isabs(self.schema_file):
            return self.schema_file
        return os.path.normpath(os.path.join(self.folder, self.schema_file))

    @property
    def schemas(self) -> SchemaManager:
        if self._schemas is None:
            path = self.schema_path
            if self.schema_file is not None and not os.path.exists(path):
                raise FileNotFoundError(f'schema file not found: {path}')
            self._schemas = SchemaManager.load(path)
        return self._schemas

    @property
    def envs(self) -> EnvironManager:
        return EnvironManager(self.folder)
