"""
Infraestructura de la aplicacion web del TFM.

Todo es serverless y se cobra por uso; en reposo el costo es practicamente cero.
Todos los recursos llevan politica de eliminacion DESTROY: `cdk destroy` borra
la pila completa, incluidos los datos (exportar antes el patron de referencia).

  Lambda web (Function URL)  ──► Bedrock (Converse)
        │                         ▲
        ├─ DynamoDB (tabla unica)  │
        ├─ S3 (PDF, texto)         │
        └─ SQS ──► Lambda trabajador (experimentos por lotes)
  Cognito (login gestionado, grupos admin / anotador / lector)
"""

import subprocess
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import (Duration, RemovalPolicy, aws_cognito as cognito, aws_dynamodb as dynamodb,
                     aws_events as events, aws_events_targets as destinos,
                     aws_ecr_assets as ecr_assets, aws_iam as iam, aws_lambda as lambda_,
                     aws_lambda_event_sources as eventos, aws_s3 as s3, aws_secretsmanager as sm,
                     aws_sqs as sqs, aws_ssm as ssm)
from constructs import Construct

RAIZ = Path(__file__).resolve().parents[1]
# Commit desplegado: cada corrida lo registra para poder reproducir el Cap. 4.
# Nombre fijo: el recolector se pausa a si mismo y una referencia a su propio nombre seria circular.
NOMBRE_RECOLECTOR = "TesisCes-Recolector"
# «-dirty» si se despliega con cambios sin commit: esa version no seria reproducible.
VERSION_CODIGO = subprocess.run(["git", "-C", str(RAIZ), "describe", "--always", "--dirty", "--abbrev=7"],
                                capture_output=True, text=True).stdout.strip() or "desconocida"
PARAMETROS = "/tesis-ces/cognito"


class PilaTesis(cdk.Stack):
    def __init__(self, scope: Construct, id_: str, **kwargs) -> None:
        super().__init__(scope, id_, **kwargs)

        tabla = dynamodb.Table(
            self, "Tabla", partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="sk", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST, removal_policy=RemovalPolicy.DESTROY,
            point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=True))
        tabla.add_global_secondary_index(
            index_name="porTipo", partition_key=dynamodb.Attribute(name="tipo", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="creado", type=dynamodb.AttributeType.STRING))

        bucket = s3.Bucket(
            self, "Documentos", removal_policy=RemovalPolicy.DESTROY, auto_delete_objects=True,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL, enforce_ssl=True,
            encryption=s3.BucketEncryption.S3_MANAGED,
            cors=[s3.CorsRule(allowed_methods=[s3.HttpMethods.POST, s3.HttpMethods.GET],
                              allowed_origins=["*"], allowed_headers=["*"])])

        dlq = sqs.Queue(self, "ColaFallidos", retention_period=Duration.days(14))
        cola = sqs.Queue(self, "ColaExperimentos", visibility_timeout=Duration.minutes(6),
                         dead_letter_queue=sqs.DeadLetterQueue(queue=dlq, max_receive_count=3))

        dlq_recoleccion = sqs.Queue(self, "ColaRecoleccionFallidos", retention_period=Duration.days(14))
        cola_recoleccion = sqs.Queue(
            self, "ColaRecoleccion", visibility_timeout=Duration.minutes(16),
            dead_letter_queue=sqs.DeadLetterQueue(queue=dlq_recoleccion, max_receive_count=5))

        secreto = sm.Secret(self, "SecretoSesion", removal_policy=RemovalPolicy.DESTROY,
                            generate_secret_string=sm.SecretStringGenerator(exclude_punctuation=True,
                                                                            password_length=64))

        imagen = dict(
            directory=str(RAIZ), file="web/Dockerfile", platform=ecr_assets.Platform.LINUX_ARM64,
            ignore_mode=cdk.IgnoreMode.DOCKER,
            # El contexto es la raiz del repo, que incluye ~5 GB de PDFs: solo se envia lo necesario.
            exclude=["*", "!web", "!04_Experimentos", "!gaceta_ces", "!01_Documento", "**/.venv", "**/__pycache__",
                     "04_Experimentos/poc", "infra"])
        entorno = {"TABLA": tabla.table_name, "BUCKET": bucket.bucket_name, "COLA": cola.queue_url,
                   "COLA_RECOLECCION": cola_recoleccion.queue_url,
                   "SECRETO_SESION_ARN": secreto.secret_arn, "PARAMETROS_COGNITO": PARAMETROS,
                   "VERSION_CODIGO": VERSION_CODIGO, "FUNCION_RECOLECTOR": NOMBRE_RECOLECTOR}

        web = lambda_.DockerImageFunction(
            self, "Web", code=lambda_.DockerImageCode.from_image_asset(**imagen, cmd=["app.main.handler"]),
            architecture=lambda_.Architecture.ARM_64, memory_size=1024, timeout=Duration.minutes(3),
            environment=entorno, description="Aplicacion web del TFM")
        trabajador = lambda_.DockerImageFunction(
            self, "Trabajador", code=lambda_.DockerImageCode.from_image_asset(**imagen, cmd=["app.worker.handler"]),
            architecture=lambda_.Architecture.ARM_64, memory_size=512, timeout=Duration.minutes(5),
            environment=entorno, description="Ejecuta los experimentos de la cola")
        # La cuenta tiene 10 de concurrencia y no admite reservas: se limita en la fuente SQS.
        trabajador.add_event_source(eventos.SqsEventSource(cola, batch_size=1, max_concurrency=3,
                                                           report_batch_item_failures=True))

        # Recoleccion de la Gaceta: 2 a la vez como maximo, con pausas: es un servidor publico del Estado.
        # El 23-oct, con 4 a la vez, la Gaceta dejo de responder; desde entonces el disparador nace
        # desactivado y se reanuda desde la web (Recoleccion -> Reanudar). Se pausa solo ante fallos.
        recolector = lambda_.DockerImageFunction(
            self, "Recolector", function_name=NOMBRE_RECOLECTOR, code=lambda_.DockerImageCode.from_image_asset(**imagen, cmd=["app.recolector.handler"]),
            architecture=lambda_.Architecture.ARM_64, memory_size=1024, timeout=Duration.minutes(15),
            ephemeral_storage_size=cdk.Size.gibibytes(1),
            environment=entorno, description="Inventario y descarga de la Gaceta Oficial del CES")
        recolector.add_event_source(eventos.SqsEventSource(cola_recoleccion, batch_size=1, max_concurrency=2,
                                                           report_batch_item_failures=True, enabled=False))
        events.Rule(self, "VigilarGaceta", schedule=events.Schedule.rate(Duration.minutes(30)),
                    description="Reanuda la recoleccion si se pauso sola y la Gaceta volvio a responder",
                    targets=[destinos.LambdaFunction(recolector, event=events.RuleTargetInput.from_object(
                        {"vigilar": True}))])
        tabla.grant_read_write_data(recolector)
        bucket.grant_read_write(recolector)
        cola_recoleccion.grant_send_messages(web)
        for f in (web, recolector):
            f.add_to_role_policy(iam.PolicyStatement(actions=["lambda:ListEventSourceMappings"], resources=["*"]))
            f.add_to_role_policy(iam.PolicyStatement(
                actions=["lambda:UpdateEventSourceMapping", "lambda:GetEventSourceMapping"],
                resources=[f"arn:aws:lambda:{self.region}:{self.account}:event-source-mapping:*"]))

        for f in (web, trabajador):
            tabla.grant_read_write_data(f)
            bucket.grant_read_write(f)
            f.add_to_role_policy(iam.PolicyStatement(
                actions=["bedrock:InvokeModel", "bedrock:Converse"],
                resources=["arn:aws:bedrock:*::foundation-model/*",
                           f"arn:aws:bedrock:*:{self.account}:inference-profile/*"]))
        cola.grant_send_messages(web)
        secreto.grant_read(web)
        # ARN armado a mano (sin referencia al parametro) para no crear un ciclo:
        # parametro -> cliente Cognito -> URL de la funcion -> funcion.
        web.add_to_role_policy(iam.PolicyStatement(
            actions=["ssm:GetParametersByPath"],
            resources=[f"arn:aws:ssm:{self.region}:{self.account}:parameter{PARAMETROS}"]))

        url = web.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE)

        pool = cognito.UserPool(
            self, "Usuarios", self_sign_up_enabled=False, sign_in_aliases=cognito.SignInAliases(email=True),
            standard_attributes=cognito.StandardAttributes(fullname=cognito.StandardAttribute(required=False)),
            user_invitation=cognito.UserInvitationConfig(
                email_subject="Acceso a la herramienta del TFM (Extracción CES)",
                email_body=cdk.Fn.join("", [
                    "Hola. Para ingresar a la herramienta entra a ", url.url, " con tu usuario "
                    "{username} y la contraseña temporal {####}. Te pedirá cambiarla al entrar."])),
            password_policy=cognito.PasswordPolicy(min_length=10),
            account_recovery=cognito.AccountRecovery.EMAIL_ONLY, removal_policy=RemovalPolicy.DESTROY)
        for grupo, descripcion in (("admin", "Gestiona corpus y experimentos"),
                                   ("anotador", "Anota y adjudica el patron de referencia"),
                                   ("lector", "Tutor y tribunal: extraer y consultar")):
            cognito.CfnUserPoolGroup(self, f"Grupo{grupo.title()}", user_pool_id=pool.user_pool_id,
                                     group_name=grupo, description=descripcion)
        dominio = pool.add_domain("Dominio", cognito_domain=cognito.CognitoDomainOptions(
            domain_prefix=f"tesis-ces-{self.account}"))
        cliente = pool.add_client(
            "Web", generate_secret=False, prevent_user_existence_errors=True,
            o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(authorization_code_grant=True),
                scopes=[cognito.OAuthScope.OPENID, cognito.OAuthScope.EMAIL, cognito.OAuthScope.PROFILE],
                callback_urls=[cdk.Fn.join("", [url.url, "auth/callback"])], logout_urls=[url.url]))

        for nombre, valor in (("pool_id", pool.user_pool_id), ("client_id", cliente.user_pool_client_id),
                              ("dominio", f"{dominio.domain_name}.auth.{self.region}.amazoncognito.com")):
            ssm.StringParameter(self, f"Param{nombre}", parameter_name=f"{PARAMETROS}/{nombre}",
                                string_value=valor)

        cdk.CfnOutput(self, "Url", value=url.url)
        cdk.CfnOutput(self, "UserPoolId", value=pool.user_pool_id)
        cdk.CfnOutput(self, "Bucket", value=bucket.bucket_name)
        cdk.CfnOutput(self, "TablaNombre", value=tabla.table_name)
        cdk.CfnOutput(self, "ColaUrl", value=cola.queue_url)
