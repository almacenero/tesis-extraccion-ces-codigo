#!/usr/bin/env python3
"""Punto de entrada de CDK: una sola pila, TesisCes, en us-east-1."""

import aws_cdk as cdk

from pila import PilaTesis

app = cdk.App()
PilaTesis(app, "TesisCes", env=cdk.Environment(region="us-east-1"),
          description="TFM UIDE: extraccion de resoluciones del CES (temporal, se elimina tras la defensa)")
cdk.Tags.of(app).add("proyecto", "tesis-ces")
cdk.Tags.of(app).add("temporal", "eliminar-tras-defensa")
app.synth()
