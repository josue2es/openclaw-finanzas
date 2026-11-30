# Finanzas Dashboard — Comandos de Mantenimiento

## Acceso
- **URL:** http://<ip-del-servidor>:8501
- **Directorio:** `/home/hermes/finanzas`

## Código

```bash
# Ver branch actual
cd ~/finanzas && git branch --show-current

# Ver cambios locales sin commitear
git diff

# Descartar TODO cambio local y forzar a main remoto
cd ~/finanzas
git fetch origin
git reset --hard origin/main
sudo systemctl restart finanzas
```

## Servicio

```bash
# Estado del servicio
sudo systemctl status finanzas

# Reiniciar (tras git pull)
sudo systemctl restart finanzas

# Detener
sudo systemctl stop finanzas

# Iniciar
sudo systemctl start finanzas

# Ver logs en vivo
sudo journalctl -u finanzas -f

# Ver últimos 50 logs
sudo journalctl -u finanzas -n 50
```

## Sincronización de correos

```bash
# Manual (correos → finanzas.db)
cd ~/finanzas && python3 sync_correos.py

# El cron job lo hace automático a las 9 PM
# Job ID: af57a4b38c64
# Destino: grupo Contabilidad de Telegram
```

## Base de datos

```bash
# Tamaño de la DB
ls -lh ~/finanzas/finanzas.db

# Abrir con sqlite3
sqlite3 ~/finanzas/finanzas.db

# Backup rápido
cp ~/finanzas/finanzas.db ~/finanzas/finanzas_backup_$(date +%Y%m%d).db
```
