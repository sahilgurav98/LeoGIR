-- Run once in a dedicated LeoGIR project. Re-running preserves existing sets.
begin;

create table if not exists public.axis_profiles (
  user_id uuid primary key references auth.users(id) on delete cascade,
  username text unique not null check (username ~ '^[a-z0-9_]{3,24}$')
);

-- Keep names unique and independent of later changes to editable Auth metadata.
create or replace function public.axis_register() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.axis_profiles(user_id, username)
  values (new.id, lower(new.raw_user_meta_data->>'username'));
  return new;
end;
$$;
revoke all on function public.axis_register() from public, anon, authenticated;
drop trigger if exists axis_registration on auth.users;
create trigger axis_registration after insert on auth.users
for each row execute function public.axis_register();

-- Only the server can resolve a username. Never expose this function to visitors.
create or replace function public.axis_login_email(handle text) returns text
language sql stable security definer set search_path = '' as $$
  select u.email::text from auth.users u
  join public.axis_profiles p on p.user_id = u.id
  where p.username = handle;
$$;
revoke all on function public.axis_login_email(text) from public, anon, authenticated;
grant execute on function public.axis_login_email(text) to service_role;

create table if not exists public.axis_sets (
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  set_id uuid not null,
  day date not null,
  details jsonb not null check (jsonb_typeof(details) = 'object'),
  primary key(user_id, set_id)
);
create index if not exists axis_sets_by_day on public.axis_sets(user_id, day desc);

create table if not exists public.axis_plans (
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  day date not null,
  items jsonb not null check (jsonb_typeof(items) = 'array'),
  primary key(user_id, day)
);

alter table public.axis_profiles enable row level security;
alter table public.axis_sets enable row level security;
alter table public.axis_plans enable row level security;
revoke all on public.axis_profiles, public.axis_sets, public.axis_plans from public, anon, authenticated;
grant select, insert, update on public.axis_sets, public.axis_plans to authenticated;

drop policy if exists own_sets on public.axis_sets;
create policy own_sets on public.axis_sets for all to authenticated
using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
drop policy if exists own_plans on public.axis_plans;
create policy own_plans on public.axis_plans for all to authenticated
using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
commit;
