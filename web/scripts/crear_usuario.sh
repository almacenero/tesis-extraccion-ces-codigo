#!/usr/bin/env bash
# Crea un usuario de la herramienta y lo agrega a un grupo. Cognito le envia un
# correo con una contrasena temporal que debera cambiar al entrar.
#
# Uso: web/scripts/crear_usuario.sh correo@dominio "Nombre Apellido" admin|anotador|lector
set -euo pipefail
CORREO="$1"; NOMBRE="$2"; GRUPO="$3"
POOL=$(aws cloudformation describe-stacks --region us-east-1 --stack-name TesisCes \
  --query "Stacks[0].Outputs[?OutputKey=='UserPoolId'].OutputValue" --output text)
aws cognito-idp admin-create-user --region us-east-1 --user-pool-id "$POOL" --username "$CORREO" \
  --user-attributes Name=email,Value="$CORREO" Name=email_verified,Value=true Name=name,Value="$NOMBRE" \
  --desired-delivery-mediums EMAIL > /dev/null
aws cognito-idp admin-add-user-to-group --region us-east-1 --user-pool-id "$POOL" --username "$CORREO" \
  --group-name "$GRUPO"
echo "Usuario $CORREO creado en el grupo $GRUPO; recibira la contrasena temporal por correo."
