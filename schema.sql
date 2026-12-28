-- Esquema de la base (Supabase / PostgreSQL). No incluye datos.
-- Ejecutar completo en el SQL Editor de un proyecto NUEVO y vacío.

create extension if not exists pgcrypto with schema extensions;

-- ---------- Tablas ----------

create table public.prestamos (
  id uuid primary key default gen_random_uuid(),
  dueno text not null default 'thiago'
    check (dueno in ('thiago', 'nestor', 'facundo')),
  nombre text not null,
  apellido text not null,
  prestado bigint not null default 0 check (prestado >= 0),
  cuota_monto bigint not null default 0 check (cuota_monto >= 0),
  created_at timestamptz not null default now()
);

create table public.cuotas (
  id uuid primary key default gen_random_uuid(),
  prestamo_id uuid not null references public.prestamos(id) on delete cascade,
  numero integer not null check (numero >= 1),
  monto bigint not null check (monto >= 0),
  comentario text,
  created_at timestamptz not null default now(),
  vencimiento date not null,
  unique (prestamo_id, numero)
);

create table public.pagos (
  id uuid primary key default gen_random_uuid(),
  cuota_id uuid not null references public.cuotas(id) on delete cascade,
  monto bigint not null check (monto > 0),
  fecha date not null default ((now() at time zone 'America/Argentina/Buenos_Aires')::date),
  comentario text,
  created_at timestamptz not null default now()
);

create table public.dispositivos (
  id uuid primary key default gen_random_uuid(),
  nombre text not null,
  token_hash text not null unique,
  created_at timestamptz not null default now()
);

create table public.estado_servicios (
  servicio text primary key,
  ultimo_latido timestamptz not null default now()
);

-- ---------- Seguridad por filas (sin políticas: solo entra service_role) ----------

alter table public.prestamos enable row level security;
alter table public.cuotas enable row level security;
alter table public.pagos enable row level security;
alter table public.dispositivos enable row level security;
alter table public.estado_servicios enable row level security;

-- ---------- Vistas ----------

create view public.detalle_cuotas with (security_invoker = true) as
select c.id as cuota_id,
  p.id as prestamo_id,
  p.dueno,
  initcap((p.nombre || ' ') || p.apellido) as deudor,
  c.numero,
  count(*) over (partition by p.id) as de_cuotas,
  c.monto,
  coalesce(sum(pg.monto), 0) as pagado,
  c.monto - coalesce(sum(pg.monto), 0) as saldo,
  case
    when coalesce(sum(pg.monto), 0) >= c.monto then 'pagada'
    when coalesce(sum(pg.monto), 0) > 0 then 'parcial'
    else 'pendiente'
  end as estado,
  c.vencimiento,
  c.vencimiento < (now() at time zone 'America/Argentina/Buenos_Aires')::date
    and coalesce(sum(pg.monto), 0) < c.monto as atrasada,
  max(pg.fecha) as ultimo_pago,
  c.comentario
from public.cuotas c
join public.prestamos p on p.id = c.prestamo_id
left join public.pagos pg on pg.cuota_id = c.id
group by c.id, p.id
order by p.created_at, c.numero;

create view public.resumen_prestamos with (security_invoker = true) as
select p.id,
  p.dueno,
  initcap((p.nombre || ' ') || p.apellido) as deudor,
  p.prestado,
  count(d.cuota_id) as cantidad_cuotas,
  count(d.cuota_id) filter (where d.estado = 'pagada') as cuotas_pagas,
  count(d.cuota_id) filter (where d.estado = 'parcial') as cuotas_parciales,
  count(d.cuota_id) filter (where d.estado = 'pendiente') as cuotas_pendientes,
  count(d.cuota_id) filter (where d.atrasada) as cuotas_atrasadas,
  coalesce(sum(d.monto), 0) as monto_total,
  coalesce(sum(d.pagado), 0) as cobrado,
  coalesce(sum(d.saldo), 0) as falta_cobrar,
  case
    when coalesce(sum(d.monto), 0) > 0
      then round(100.0 * coalesce(sum(d.pagado), 0) / sum(d.monto))
    else 0
  end as porcentaje_cobrado,
  min(d.vencimiento) filter (where d.estado <> 'pagada') as proximo_vencimiento,
  count(d.cuota_id) > 0 and bool_and(d.estado = 'pagada') as saldado
from public.prestamos p
left join public.detalle_cuotas d on d.prestamo_id = p.id
group by p.id
order by p.created_at;

-- ---------- Funciones ----------

create or replace function public.fmt_plata(n numeric)
returns text language sql immutable set search_path to ''
as $$ select '$' || replace(to_char(n, 'FM999,999,999,999'), ',', '.') $$;

create or replace function public.nombre_mes(d date)
returns text language sql immutable set search_path to ''
as $$
  select (array['Enero','Febrero','Marzo','Abril','Mayo','Junio','Julio','Agosto','Septiembre','Octubre','Noviembre','Diciembre'])[extract(month from d)::int]
         || ' ' || extract(year from d)::int
$$;

create or replace function public.registrar_latido(p_servicio text)
returns void language sql security definer set search_path to ''
as $$
  insert into public.estado_servicios (servicio, ultimo_latido)
  values (p_servicio, now())
  on conflict (servicio) do update set ultimo_latido = now();
$$;

create or replace function public.resumen_esp32(p_token text)
returns json language plpgsql security definer set search_path to ''
as $function$
declare
  hoy date := (now() at time zone 'America/Argentina/Buenos_Aires')::date;
  fin date := (date_trunc('month', (now() at time zone 'America/Argentina/Buenos_Aires')::date) + interval '1 month - 1 day')::date;
  n int; n_atr int;
  s_total numeric; s_atr numeric;
  bot_ok boolean;
  msg text; prev text; mes_txt text;
  rec record;
begin
  if p_token is null or not exists (
    select 1 from public.dispositivos d
    where d.token_hash = encode(extensions.digest(p_token, 'sha256'), 'hex')
  ) then
    raise exception 'token invalido' using errcode = '28000';
  end if;

  select
    count(*),
    count(*) filter (where vencimiento < hoy),
    coalesce(sum(saldo), 0),
    coalesce(sum(saldo) filter (where vencimiento < hoy), 0)
  into n, n_atr, s_total, s_atr
  from public.detalle_cuotas
  where estado <> 'pagada' and vencimiento <= fin;

  bot_ok := exists (
    select 1 from public.estado_servicios
    where servicio = 'bot' and ultimo_latido > now() - interval '3 minutes'
  );

  if n = 0 then
    return json_build_object('cantidad', 0, 'atrasadas', 0, 'bot_activo', bot_ok, 'mensaje', null);
  end if;

  msg := '📅 Cobros pendientes hasta ' || public.nombre_mes(hoy);

  if not bot_ok then
    msg := msg || E'\n\n🔴 El bot de la PC está apagado: no vas a poder marcar cobros desde Telegram hasta que lo prendas (python bot.py).';
  end if;

  prev := null;
  for rec in
    select deudor, numero, de_cuotas, monto, saldo, estado, vencimiento, atrasada
    from public.detalle_cuotas
    where estado <> 'pagada' and vencimiento <= fin
    order by vencimiento, deudor
  loop
    mes_txt := public.nombre_mes(rec.vencimiento);
    if mes_txt is distinct from prev then
      msg := msg || E'\n\n📆 ' || mes_txt || ':';
      prev := mes_txt;
    end if;
    msg := msg || E'\n• ' || rec.deudor || ' — cuota ' || rec.numero || '/' || rec.de_cuotas
                || ' — ' || public.fmt_plata(rec.saldo);
    if rec.estado = 'parcial' then
      msg := msg || ' (saldo de ' || public.fmt_plata(rec.monto) || ')';
    end if;
    if rec.atrasada then
      msg := msg || ' ⚠️ atrasada (venció ' || to_char(rec.vencimiento, 'DD/MM') || ')';
    else
      msg := msg || ' (vence ' || to_char(rec.vencimiento, 'DD/MM') || ')';
    end if;
  end loop;

  msg := msg || E'\n\n';
  if n_atr > 0 then
    msg := msg || '⚠️ Atrasado: ' || public.fmt_plata(s_atr) || E'\n';
  end if;
  msg := msg || 'Total a cobrar hasta fin de mes: ' || public.fmt_plata(s_total);

  if length(msg) > 4000 then
    msg := left(msg, 3990) || E'\n…';
  end if;

  return json_build_object(
    'cantidad', n,
    'atrasadas', n_atr,
    'bot_activo', bot_ok,
    'mensaje', msg
  );
end;
$function$;

-- ---------- Alta atómica ----------

-- Crea el préstamo y sus cuotas en una sola transacción: o se guarda todo o nada.
create or replace function public.crear_prestamo(
  p_dueno text, p_nombre text, p_apellido text, p_prestado bigint,
  p_cantidad_cuotas integer, p_cuota_monto bigint, p_primer_vencimiento date
)
returns uuid language plpgsql set search_path to ''
as $$
declare
  nuevo_id uuid;
begin
  if p_cantidad_cuotas is null or p_cantidad_cuotas < 1 then
    raise exception 'Tiene que haber al menos 1 cuota';
  end if;

  insert into public.prestamos (dueno, nombre, apellido, prestado, cuota_monto)
  values (p_dueno, p_nombre, p_apellido, p_prestado, p_cuota_monto)
  returning id into nuevo_id;

  insert into public.cuotas (prestamo_id, numero, monto, vencimiento)
  select nuevo_id, i, p_cuota_monto,
         (p_primer_vencimiento + make_interval(months => i - 1))::date
  from generate_series(1, p_cantidad_cuotas) as i;

  return nuevo_id;
end;
$$;

revoke execute on function public.crear_prestamo(text, text, text, bigint, integer, bigint, date)
  from public, anon, authenticated;
grant execute on function public.crear_prestamo(text, text, text, bigint, integer, bigint, date)
  to service_role;

-- ---------- Permisos ----------

revoke all on public.prestamos, public.cuotas, public.pagos, public.dispositivos,
  public.estado_servicios, public.detalle_cuotas, public.resumen_prestamos
  from anon, authenticated;

grant select, insert, update, delete on public.prestamos, public.cuotas, public.pagos,
  public.dispositivos, public.estado_servicios to service_role;
grant select on public.detalle_cuotas, public.resumen_prestamos to service_role;

revoke execute on function public.registrar_latido(text) from public, anon, authenticated;
grant execute on function public.registrar_latido(text) to service_role;

-- El ESP32 usa la clave publishable (rol anon) y se valida con su token
grant execute on function public.resumen_esp32(text) to anon, service_role;

-- ---------- Alta del ESP32 ----------
-- Reemplazar TU_TOKEN por un token largo y aleatorio (el mismo que va en el sketch)
-- y ejecutar a mano. No guardar el token real en este archivo.
--
-- insert into public.dispositivos (nombre, token_hash)
-- values ('esp32', encode(extensions.digest('TU_TOKEN', 'sha256'), 'hex'));
