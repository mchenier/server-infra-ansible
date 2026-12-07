#!/usr/bin/with-contenv bash
sed -i "s/theme = 'ngclient';/theme = 'ngax';/g" /app/duplicati/webroot/index.html 2>/dev/null || true
