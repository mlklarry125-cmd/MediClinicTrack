-- Split ALL policies into operation-specific policies so SELECT does not
-- inherit a broader staff mutation policy and Supabase's linter stays clean.
begin;

drop policy if exists appointment_types_manage_staff on public.appointment_types;
create policy appointment_types_insert_staff on public.appointment_types
for insert to authenticated
with check (
  private.current_app_role() = 'system_admin'::public.app_role
  or (private.current_app_role() in ('clinic_manager'::public.app_role,'receptionist'::public.app_role)
      and clinic_id = (select private.current_clinic_id()))
);
create policy appointment_types_update_staff on public.appointment_types
for update to authenticated
using (
  private.current_app_role() = 'system_admin'::public.app_role
  or (private.current_app_role() in ('clinic_manager'::public.app_role,'receptionist'::public.app_role)
      and clinic_id = (select private.current_clinic_id()))
)
with check (
  private.current_app_role() = 'system_admin'::public.app_role
  or (private.current_app_role() in ('clinic_manager'::public.app_role,'receptionist'::public.app_role)
      and clinic_id = (select private.current_clinic_id()))
);
create policy appointment_types_delete_staff on public.appointment_types
for delete to authenticated
using (
  private.current_app_role() = 'system_admin'::public.app_role
  or (private.current_app_role() in ('clinic_manager'::public.app_role,'receptionist'::public.app_role)
      and clinic_id = (select private.current_clinic_id()))
);

drop policy if exists follow_up_manage_staff on public.follow_up_tasks;
create policy follow_up_insert_staff on public.follow_up_tasks
for insert to authenticated
with check (
  private.current_app_role() = 'system_admin'::public.app_role
  or (
    private.current_app_role() in ('receptionist'::public.app_role,'clinician'::public.app_role,'clinic_manager'::public.app_role)
    and exists (select 1 from public.profiles p
                where p.id = follow_up_tasks.patient_id
                  and p.clinic_id = (select private.current_clinic_id()))
  )
);
create policy follow_up_update_staff on public.follow_up_tasks
for update to authenticated
using (
  private.current_app_role() = 'system_admin'::public.app_role
  or (
    private.current_app_role() in ('receptionist'::public.app_role,'clinician'::public.app_role,'clinic_manager'::public.app_role)
    and exists (select 1 from public.profiles p
                where p.id = follow_up_tasks.patient_id
                  and p.clinic_id = (select private.current_clinic_id()))
  )
)
with check (
  private.current_app_role() = 'system_admin'::public.app_role
  or (
    private.current_app_role() in ('receptionist'::public.app_role,'clinician'::public.app_role,'clinic_manager'::public.app_role)
    and exists (select 1 from public.profiles p
                where p.id = follow_up_tasks.patient_id
                  and p.clinic_id = (select private.current_clinic_id()))
  )
);
create policy follow_up_delete_staff on public.follow_up_tasks
for delete to authenticated
using (
  private.current_app_role() = 'system_admin'::public.app_role
  or (
    private.current_app_role() in ('receptionist'::public.app_role,'clinician'::public.app_role,'clinic_manager'::public.app_role)
    and exists (select 1 from public.profiles p
                where p.id = follow_up_tasks.patient_id
                  and p.clinic_id = (select private.current_clinic_id()))
  )
);

commit;
