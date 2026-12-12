"""Database root fields -> cloud fields (core/common.py applies them; a cloud field the consumer set wins).

Design: docs/superpowers/specs/2026-12-12-database-design.md. Paths are relative to spec.<cloud> and name the
sub-block the root fields pick (aws.instance / aws.aurora, gcp.postgresql / gcp.mysql).
"""
import re

from registry.core.keys import key_for
from registry.xrds.cache.common import aws_window

GCP_DAYS = {'monday': 1, 'tuesday': 2, 'wednesday': 3, 'thursday': 4, 'friday': 5, 'saturday': 6, 'sunday': 7}


def aws_block(eff: dict) -> str:
    return 'aurora' if eff.get('aurora') else 'instance'


def gcp_block(eff: dict) -> str:
    return 'mysql' if eff.get('engine') == 'mysql' else 'postgresql'


def gcp_version(engine: str, version: str) -> str:
    """"16" / "16.4" -> POSTGRES_16; "8.0" -> MYSQL_8_0, "8.4" -> MYSQL_8_4, "5.7" -> MYSQL_5_7."""
    m = re.fullmatch(r'(\d+)(?:\.(\d+))?(?:\.\d+)?', str(version))
    if not m:
        raise ValueError(f'spec.engineVersion {version!r}: expected "MAJOR" or "MAJOR.MINOR", e.g. "16" or "8.0"')
    major, minor = m.group(1), m.group(2)
    if engine == 'postgres':
        return f'POSTGRES_{major}'
    if minor is None:
        raise ValueError(f'spec.engineVersion {version!r}: MySQL on GCP needs "MAJOR.MINOR", e.g. "8.0"')
    return f'MYSQL_{major}_{minor}'


def _aws(eff: dict) -> list[tuple]:
    block = aws_block(eff)
    aurora = block == 'aurora'
    out = []

    def put(field, value, root):
        out.append((f'{block}.{field}', value, root))

    engine = eff['engine']
    if aurora:
        if engine == 'mariadb':
            raise ValueError('spec.aurora: Aurora runs postgres or mysql, not mariadb')
        put('engine', f'aurora-{"postgresql" if engine == "postgres" else "mysql"}', 'engine')
    else:
        put('engine', engine, 'engine')
    if eff.get('engineVersion') is not None:
        put('engineVersion', str(eff['engineVersion']), 'engineVersion')
    if eff.get('storageGb') is not None:
        if aurora:
            raise ValueError('spec.storageGb: Aurora storage grows by itself; leave it unset')
        put('allocatedStorage', eff['storageGb'], 'storageGb')
    if eff.get('highAvailability') is not None:
        if aurora:
            if eff['highAvailability']:
                put('instances', {'one': {}, 'two': {}}, 'highAvailability')
        else:
            put('multiAz', eff['highAvailability'], 'highAvailability')
    for root, field in (('databaseName', 'databaseName' if aurora else 'dbName'),
                        ('username', 'masterUsername' if aurora else 'username'),
                        ('port', 'port'), ('backupRetentionDays', 'backupRetentionPeriod')):
        if eff.get(root) is not None:
            put(field, eff[root], root)
    if eff.get('maintenanceWindow'):
        put('preferredMaintenanceWindow' if aurora else 'maintenanceWindow', aws_window(eff['maintenanceWindow']),
            'maintenanceWindow')
    key = key_for(eff, 'aws', (eff.get('aws') or {}).get('region'))
    if key:
        put('kmsKeyId', key, 'encryptionKey.aws')
        put('storageEncrypted', True, 'encryptionKey.aws')
    return out


def _gcp(eff: dict) -> list[tuple]:
    engine = eff['engine']
    if engine == 'mariadb':
        raise ValueError('spec.engine mariadb: Cloud SQL runs postgres or mysql')
    if eff.get('aurora'):
        raise ValueError('spec.aurora: Aurora is AWS only')
    if eff.get('port') is not None:
        raise ValueError('spec.port: Cloud SQL ports are fixed (5432 / 3306); leave it unset')
    block = gcp_block(eff)
    out = []

    def put(field, value, root):
        out.append((f'{block}.{field}', value, root))

    if eff.get('engineVersion') is not None:
        put('databaseVersion', gcp_version(engine, eff['engineVersion']), 'engineVersion')
    if eff.get('storageGb') is not None:
        put('diskSize', eff['storageGb'], 'storageGb')
    if eff.get('highAvailability') is not None:
        put('availabilityType', 'REGIONAL' if eff['highAvailability'] else 'ZONAL', 'highAvailability')
    if eff.get('databaseName') is not None:
        put('dbName', eff['databaseName'], 'databaseName')
    if eff.get('username') is not None:
        put('userName', eff['username'], 'username')
    days = eff.get('backupRetentionDays')
    if days is not None:
        put('backupConfiguration.enabled', days > 0, 'backupRetentionDays')
        if days > 0:
            put('backupConfiguration.retainedBackups', days, 'backupRetentionDays')
            put('backupConfiguration.retentionUnit', 'COUNT', 'backupRetentionDays')
    mw = eff.get('maintenanceWindow')
    if mw:
        put('maintenanceWindowDay', GCP_DAYS[mw['day']], 'maintenanceWindow')
        put('maintenanceWindowHour', int(mw['startTime'].split(':')[0]), 'maintenanceWindow')
    key = key_for(eff, 'gcp', (eff.get('gcp') or {}).get('region') or 'us-central1')
    if key:
        put('encryptionKeyName', key, 'encryptionKey.gcp')
    return out


def entries(eff: dict) -> list[tuple]:
    return {'aws': _aws, 'gcp': _gcp}[eff['provider']](eff)
