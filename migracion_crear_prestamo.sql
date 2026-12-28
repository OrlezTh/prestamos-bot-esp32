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
