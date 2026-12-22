# OpsDesk Platform — arquitetura

## Objetivo e escopo

A OpsDesk Platform será uma plataforma para gerenciamento de incidentes de TI. A primeira versão será um monólito modular: uma aplicação FastAPI organizada por domínio, com API stateless e PostgreSQL como banco principal. Essa forma mantém a implantação simples no início e permite escalar réplicas sem estado de sessão local.

O escopo inicial da API compreende **Health, Users, Auth e Incidents**. Os módulos **Teams, Services e Audit** serão adicionados progressivamente quando os fluxos de negócio justificarem sua existência. Até lá, incidentes podem conter atribuições simples, sem introduzir prematuramente entidades e relacionamentos adicionais.

## Tecnologias escolhidas

- Python e FastAPI para a API HTTP.
- PostgreSQL como banco relacional.
- SQLAlchemy para persistência e connection pooling.
- Alembic para migrations controladas.
- Pytest para testes unitários e de integração.
- Docker e Docker Compose para build e ambiente local reproduzível.
- GitHub Actions para CI e Trivy para análise de vulnerabilidades.
- Linux, Shell e Ansible para operação e automação.
- Kubernetes com k3d para o primeiro ambiente orquestrado local.
- Prometheus, Grafana, Loki, OpenTelemetry e Jaeger para observabilidade.
- Terraform e DigitalOcean ou AWS para uma etapa posterior de infraestrutura em Cloud.

## Organização modular

Estrutura de referência da aplicação:

```text
app/
├── main.py
├── api/
│   ├── router.py
│   └── v1/
├── core/
│   ├── config.py
│   ├── security.py
│   └── logging.py
├── db/
│   ├── session.py
│   └── base.py
└── modules/
    ├── health/
    ├── users/
    ├── auth/
    └── incidents/
```

Cada módulo de domínio poderá conter rotas, schemas, serviços, repositórios e modelos conforme a necessidade. A camada HTTP não deve concentrar regras de negócio ou acesso direto ao banco. A API terá prefixo versionado `/api/v1`.

## Módulos iniciais

- **Health:** liveness e readiness. A readiness considera dependências necessárias à operação.
- **Users:** cadastro, consulta e estado das contas.
- **Auth:** login, emissão e renovação de tokens, logout e validação de acesso.
- **Incidents:** criação, consulta, atribuição inicial e transições de estado.

Teams, Services e Audit ficam fora do escopo inicial. A linha do tempo do incidente será mantida por eventos associados ao próprio incidente.

## Ciclo de vida dos incidentes

Estados iniciais:

- `open`: registrado e aguardando triagem.
- `in_progress`: investigação ou mitigação em andamento.
- `resolved`: solução aplicada, aguardando confirmação ou eventual reabertura.
- `closed`: resolução confirmada e incidente encerrado.

Transições permitidas:

| Estado atual | Próximo estado | Regra |
|---|---|---|
| `open` | `in_progress` | Usuário autorizado inicia o trabalho. |
| `in_progress` | `resolved` | Usuário autorizado registra a resolução. |
| `resolved` | `closed` | Usuário autorizado confirma o encerramento. |
| `resolved` | `in_progress` | Usuário autorizado reabre por solução insuficiente ou recorrência. |

Transições `open` para `resolved` ou `closed`, `in_progress` para `closed`, `closed` para qualquer estado e transição para o mesmo estado são bloqueadas. Uma recorrência após `closed` gera um novo incidente relacionado. Resolução exige descrição. Cada transição válida registra estado anterior e novo, ator e horário; transições inválidas não alteram o estado.

## Modelo inicial de dados

- **users:** ID UUID, nome, e-mail único, hash de senha, papel (`admin` ou `user`), estado ativo e timestamps. `role` e `is_active` têm defaults na aplicação e no PostgreSQL; `ck_users_role` limita os papéis e `uq_users_email` garante e-mail único.
- **auth_sessions:** ID UUID, usuário, criação e estado/reason de revogação. `user_id` referencia `users.id` com `ON DELETE CASCADE`; `ix_auth_sessions_user_id` auxilia a busca das sessões do usuário.
- **auth_refresh_tokens:** ID UUID, sessão, hash do token, emissão, expiração, consumo, revogação e referência opcional ao token substituto. `session_id` referencia `auth_sessions.id` com `ON DELETE CASCADE`; `replaced_by_id` referencia a própria tabela com `ON DELETE SET NULL`. `uq_auth_refresh_tokens_token_hash` impede hashes duplicados; índices cobrem sessão e expiração.
- **incidents:** ID interno, identificador público legível (por exemplo, `INC-000001`), título, descrição, severidade, prioridade, estado, responsável/atribuído quando aplicável, criador, timestamps e horário de resolução.
- **incident_events:** incidente, autor, tipo de evento, estado anterior/novo quando aplicável, descrição e horário. Permite reconstruir a linha do tempo.

`AuthSession.user` associa uma sessão ao usuário; `AuthSession.refresh_tokens` e `AuthRefreshToken.session` representam a relação sessão/tokens. A coleção de tokens usa `delete-orphan` no ORM, em consonância com a exclusão em cascata no banco. O token original não é armazenado.

A Etapa 1 da Entrega 3 implementa `users`, `auth_sessions` e `auth_refresh_tokens` na migration `0002_users_auth`, posterior à baseline `0001_empty_baseline`. As tabelas são criadas e revertidas por Alembic; a aplicação não cria schema implicitamente ao iniciar. As migrations e constraints foram verificadas em PostgreSQL 16 isolado, incluindo downgrade para a baseline e novo upgrade. Os testes exercitam a metadata, schemas e ciclo da migration.

Na Entrega 3, a Etapa 1 estabeleceu o schema e schemas Pydantic; a Etapa 2 adicionou Argon2id; e as subetapas de JWT, autenticação persistida, login, refresh rotativo, logout, RBAC e provisionamento inicial controlado estão implementadas. A Entrega 3 não inclui endpoints administrativos de negócio nem autorização detalhada de incidentes.

## Segurança e autenticação

### Senhas

Senhas são processadas por `app.modules.auth.passwords.PasswordService` e armazenadas somente como hash **Argon2id**, nunca em texto claro ou em formato reversível. A biblioteca é `argon2-cffi`; o serviço usa geração de salt e verificação da biblioteca, trata entradas malformadas como falha genérica e oferece hash substituto após validação bem-sucedida quando `check_needs_rehash` identificar parâmetros antigos. A senha é limitada a 1–1024 caracteres. O hash permanece campo interno de persistência e não faz parte de `UserRead`.

Defaults calibrados localmente: `memory_cost=32768 KiB`, `time_cost=2`, `parallelism=1`, `hash_length=32` bytes e `salt_len=16` bytes. Todos são sobrescrevíveis por variáveis `OPSDESK_PASSWORD_HASH_*`, validadas na configuração (memória 8192–262144 KiB; tempo 1–6; paralelismo 1–4; hash 16–64 bytes; salt 16–32 bytes). A memória de Argon2 é por operação: com 32 MiB e N verificações simultâneas, reservar aproximadamente N × 32 MiB para o trabalho de hashing, além da memória da aplicação. O serviço não implementa limitação de concorrência; o rate limiting de login continua requisito antes de exposição pública.

O benchmark reproduzível está em `scripts/benchmark_argon2id.py` e é executado fora do pytest. Ele usa entrada sintética, mede hash e verify após aquecimento, registra mediana/p95 e ambiente, e não imprime hash ou senha. O relatório JSON fica no caminho passado por `--output`; a metodologia e os resultados medidos estão registrados no ADR-005 em `decisions.md`.

### JWT e sessões

- Access token com validade inicial de **15 minutos**.
- Refresh token com validade inicial de **7 dias**, uso único e rotação a cada renovação.
- Refresh token opaco com 256 bits de entropia, validade de **7 dias**, uso único e rotação obrigatória. `auth_refresh_tokens` mantém uma linha por token emitido e persiste somente SHA-256 do valor; o token bruto nunca é registrado no banco ou nos logs.
- `POST /api/v1/auth/login` entrega o primeiro par de tokens e `POST /api/v1/auth/refresh` recebe `refresh_token` em JSON e devolve access e refresh novos. O transporte no corpo JSON é uma escolha provisória adequada ao cliente API atual; para navegador, manter tokens em JavaScript aumenta exposição a XSS. Um cliente web deverá preferir cookie `HttpOnly`, `Secure` e `SameSite` com proteção CSRF antes de ser introduzido.
- Refresh e logout adquirem locks na mesma ordem: primeiro a linha de `auth_sessions`, depois as linhas de `auth_refresh_tokens`; refresh bloqueia o usuário por último. O refresh descobre a sessão pelo hash sem bloquear o token, bloqueia a sessão e então bloqueia/revalida o token. Essa ordem evita ciclo de locks com logout, que bloqueia sessão e atualiza a família. Consumo, inserção, emissão JWT e commit de refresh são atômicos; falha provoca rollback.
- Reutilização de token consumido revoga a sessão e todos os refresh tokens ainda não revogados daquela sessão, em uma transação. Uma renovação concorrente com o mesmo token é serializada: uma chamada pode concluir a rotação, mas a segunda vê o anterior consumido e revoga a família, invalidando também o token novo que a primeira recebeu. Clientes devem evitar renovações paralelas e iniciar novo login após rejeição por reutilização.
- Access JWT implementado nesta etapa com `PyJWT` 2.15.1 e HS256. Claims obrigatórias: `sub` (UUID do usuário), `iss`, `aud`, `iat` (Unix UTC), `exp` (Unix UTC), `jti` (UUID único) e `sid` (UUID da sessão). O payload contém somente esses identificadores e metadados de validação, sem senha, hash, refresh token ou dados pessoais.
- A emissão usa 15 minutos por padrão. A validação fixa a allowlist `HS256` no código, verifica assinatura, emissor, audiência, tipos/formato das claims e datas. Falhas retornam erro interno `InvalidAccessToken` sem detalhe criptográfico.
- `GET /api/v1/auth/me` usa a dependência reutilizável `get_authenticated_identity`: extrai Bearer, valida o JWT e consulta usuário e sessão em uma única consulta SQLAlchemy assíncrona. A consulta exige usuário ativo e sessão não revogada cuja chave e `user_id` correspondam aos `sub` e `sid` validados. Falha de credencial retorna 401 genérico com `WWW-Authenticate: Bearer`; erro operacional do banco não é convertido em 401.
- `POST /api/v1/auth/login` recebe JSON `email` e `password`; o e-mail é normalizado para minúsculas e espaços externos removidos. Credenciais incorretas, e-mail inexistente e usuário inativo recebem o mesmo 401. Requests inválidos recebem 422 sem refletir valores enviados. Resposta contém access token, refresh token, suas durações e `user` usando `UserRead`; nenhum hash ou dado interno da sessão é retornado.
- O login consulta e bloqueia a linha do usuário durante a verificação Argon2id. Para hash obsoleto, atualiza condicionalmente pelo ID e hash anterior, evitando sobrescrever alteração concorrente. Na mesma transação, cria e faz flush de `AuthSession`, emite o JWT com os IDs de usuário e sessão e então confirma a transação. Falha na emissão ou no commit provoca rollback; o JWT só é retornado após commit bem-sucedido. Falhas operacionais propagam sem serem mascaradas como credenciais inválidas.
- O endpoint `/api/v1/auth/refresh` calcula SHA-256 do valor recebido e busca o registro correspondente sob bloqueio. Rejeita token desconhecido, expirado ou revogado, sessão revogada e usuário inativo. Ao rotacionar, marca o anterior como consumido e vincula `replaced_by_id` ao novo registro. O hash e o consumo são confirmados junto do access JWT na mesma transação.
- Ao reapresentar token consumido, a aplicação identifica a sessão pela linha persistida, grava `revoked_at`/`revoke_reason=refresh_reuse` na sessão e revoga os demais tokens da cadeia. O cliente recebe somente erro genérico 401. Token desconhecido não permite identificar ou revogar sessão alguma.
- `POST /api/v1/auth/logout` exige o Bearer validado por `get_authenticated_identity`, não recebe IDs no corpo e responde `204 No Content` após o commit. O serviço bloqueia a sessão por `id` e `user_id`, define `revoked_at`/`revoke_reason=logout` e revoga os refresh tokens ainda não revogados. A dependência existente passa a rejeitar tanto access JWTs anteriores quanto refresh tokens da sessão; não há blacklist JWT.
- Logout é idempotente no banco. Uma requisição que já passou pela autenticação e aguardou o lock de um logout concorrente retorna 204 ao encontrar a sessão revogada. Uma requisição posterior com o mesmo access JWT recebe 401 porque a dependência rejeita a sessão revogada. Se refresh obtém primeiro o lock, pode rotacionar e commit; logout espera e revoga a sessão e o token recém-criado. Se logout obtém primeiro, refresh espera e retorna 401 sem emitir substituto. Para operações simultâneas, vence quem obtém primeiro o lock da sessão; qualquer token entregue antes do commit de logout passa a ser rejeitado depois desse commit.
- RBAC usa somente os papéis persistidos `admin` e `user`. `require_roles("admin")` (ou um conjunto permitido) reutiliza `get_authenticated_identity`, que lê o usuário ativo e a sessão no PostgreSQL. Papel ausente, inválido ou não permitido recebe 403; autenticação inválida e sessão revogada continuam 401. Claims de papel não são usadas. Atualmente não há endpoint de negócio administrativo; a dependência é reutilizável e testada sem introduzir rota artificial em produção.
- `UserCreate` não aceita `role` e rejeita campos extras. Nenhum endpoint público cria ou altera papel. O único provisionamento privilegiado é o comando interativo `opsdesk-admin provision-first-admin` (também `python -m app.cli.admin provision-first-admin`), destinado a operador com acesso administrativo ao ambiente e credenciais PostgreSQL.
- O comando recebe senha por prompt oculto com confirmação, valida/normaliza nome e e-mail por `UserCreate`, calcula Argon2id e cria `role=admin` em transação. Um `pg_advisory_xact_lock` global serializa tentativas; após adquiri-lo, o serviço confirma que o e-mail não existe e que `users` está vazia. Assim, tentativas concorrentes não criam dois administradores, e usuário existente nunca é promovido. Erros são reportados sem traceback, senha ou hash.
- A proteção inicial não mantém um registro histórico separado: se todas as contas forem removidas do banco, a tabela volta a ficar vazia e o comando pode ser executado novamente. Rebootstrap após limpeza total deve ser tratado como operação explícita de recuperação pelo operador. Não há gestão de papéis nem endpoints administrativos de negócio nesta etapa.
- Validação criptográfica confirma assinatura, claims e prazo `exp` do access JWT. A autenticação completa também exige que usuário e sessão existam e que o estado atual no PostgreSQL seja autorizado. `AuthSession` não possui campo de expiração; sua validade operacional é controlada por `revoked_at`, enquanto o access token expira por `exp`. A resposta `/auth/me` segue `UserRead` e não inclui hash, token ou dados da sessão.
- `OPSDESK_JWT_SECRET` é obrigatório e precisa ser uma chave URL-safe gerada com pelo menos 32 bytes aleatórios. Gere uma chave local com `python -c 'import secrets; print(secrets.token_urlsafe(32))'`; configure-a em `.env` ou no mecanismo externo de Secrets do ambiente. O placeholder de `.env.example` é deliberadamente inválido. `.env` não deve ser versionado.
- Configuração: `OPSDESK_JWT_ALGORITHM=HS256` (único valor aceito), `OPSDESK_JWT_ISSUER`, `OPSDESK_JWT_AUDIENCE`, `OPSDESK_JWT_ACCESS_TOKEN_MINUTES` (15) e `OPSDESK_JWT_CLOCK_SKEW_SECONDS` (0). O skew permitido é limitado a 60 segundos.
- Nesta fase, HS256 exige compartilhar o mesmo segredo entre processos. Antes de produção, definir rotação, distribuição e sobreposição de chaves (ou migração para assinatura assimétrica), além de consulta ao estado de usuário/sessão no PostgreSQL. A validação atual é somente criptográfica e estrutural.
- Validar assinatura, allowlist explícita de algoritmo, emissor, audiência, claims temporais e estado persistido de usuário/sessão.
- Rejeitar `alg=none`, algoritmos inesperados e claims obrigatórias ausentes. Usuários desabilitados e sessões revogadas não autenticam nem renovam tokens.
- Chaves de assinatura serão fornecidas por Secrets externos ao código e à imagem, com rotação planejada antes de produção.
- Respostas de autenticação serão genéricas. Logs nunca conterão tokens nem cabeçalhos `Authorization`.

As durações são valores iniciais para revisão conforme o cliente e os fluxos de uso forem definidos.

### Configuração, logs e Secrets

Configurações serão validadas na inicialização e fornecidas por variáveis de ambiente. `.env.example` conterá apenas nomes e valores fictícios; arquivos `.env` reais não serão versionados e terão permissões restritas. Nenhum Secret será embutido no código, Dockerfile, imagem, manifest versionado ou log.

Em produção, Secrets virão do mecanismo seguro do ambiente, como Secrets do Kubernetes com proteção apropriada ou serviço de Secrets do provedor Cloud. Terraform não deverá guardar valores secretos em código ou state sem proteção explícita.

Logs estruturados incluirão timestamp, nível, serviço, ambiente e request/correlation ID. Senhas, hashes, JWTs, refresh tokens, chaves, strings de conexão com credenciais, cabeçalhos de autorização e dados pessoais desnecessários serão redigidos. Stack traces e detalhes internos não serão enviados ao cliente.

## Connection pooling

Será usado o pool do SQLAlchemy com valores iniciais explícitos para o laboratório:

- `pool_size=5`
- `max_overflow=5`
- `pool_timeout=30s`
- `pool_pre_ping=True`
- `pool_recycle` definido conforme o limite de vida das conexões da infraestrutura

Sessões serão curtas, vinculadas ao escopo da requisição e sempre fechadas. Transações não ficarão abertas durante chamadas externas ou tarefas demoradas.

Cada processo tem seu próprio pool. O limite superior de conexões diretas será calculado como:

```text
réplicas × processos por réplica × (pool_size + max_overflow)
```

O orçamento total deve ficar abaixo de `max_connections` do PostgreSQL, reservando conexões para migrations, administração e monitoramento. Aumentar réplicas ou workers exige recalcular esse orçamento. Se a escala exceder a capacidade de conexões diretas, será avaliado PgBouncer ou pooler gerenciado antes de elevar o limite do banco. Os valores acima são baseline de desenvolvimento, não garantia de capacidade de produção.

## Estratégia de testes

- Testes unitários das regras de negócio, autorização e transições sem dependência de infraestrutura externa.
- Testes de integração com PostgreSQL isolado, migrations aplicadas e dados independentes por teste.
- Testes HTTP de autenticação, permissões, contratos, erros e validação.
- Validação de migrations a partir de banco vazio e entre revisões.
- Cobertura será acompanhada como indicador, sem substituir revisão de cenários e comportamento.

## Evolução da infraestrutura

1. Desenvolvimento local com Docker Compose e PostgreSQL persistente em volume nomeado.
2. CI com testes, build e análise Trivy; migrations como etapa explícita e controlada.
3. Scripts Linux e Ansible para operação repetível.
4. Observabilidade integrada com métricas, logs e traces.
5. Kubernetes local com k3d após o gate operacional definido no roadmap.
6. Terraform e Cloud após escolha de provedor, revisão de plano e avaliação de custo.

Compose não representa automaticamente produção. Recursos em Cloud não serão mantidos sem necessidade; custos, desligamento e recuperação serão documentados para a etapa correspondente.
