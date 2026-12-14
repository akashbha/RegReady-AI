-- Optional Manual Dashboard SQL for Supabase Storage Object Policies
-- Execute in Supabase Dashboard -> SQL Editor (which runs with supabase_storage_admin privileges)
-- if storage.objects policies were deferred during remote pooler migration 0002.

DROP POLICY IF EXISTS storage_msme_docs_owner_read ON storage.objects;
CREATE POLICY storage_msme_docs_owner_read
    ON storage.objects FOR SELECT
    USING (
        bucket_id = 'msme-documents'
        AND auth.uid() IS NOT NULL
        AND (
            (storage.foldername(name))[1] = auth.uid()::text
            OR public.current_user_role() = 'admin'
            OR (
                public.current_user_role() = 'reviewer'
                AND EXISTS (
                    SELECT 1
                    FROM public.escalation_cases ec
                    JOIN public.business_cases bc ON bc.id = ec.case_id
                    WHERE ec.assigned_reviewer_id = auth.uid()
                      AND (
                          bc.owner_user_id::text = (storage.foldername(name))[1]
                          OR bc.id::text = (storage.foldername(name))[1]
                      )
                )
            )
        )
    );

DROP POLICY IF EXISTS storage_msme_docs_owner_insert ON storage.objects;
CREATE POLICY storage_msme_docs_owner_insert
    ON storage.objects FOR INSERT
    WITH CHECK (
        bucket_id = 'msme-documents'
        AND auth.uid() IS NOT NULL
        AND (storage.foldername(name))[1] = auth.uid()::text
    );

DROP POLICY IF EXISTS storage_readiness_artifacts_read ON storage.objects;
CREATE POLICY storage_readiness_artifacts_read
    ON storage.objects FOR SELECT
    USING (
        bucket_id = 'readiness-artifacts'
        AND auth.uid() IS NOT NULL
        AND (
            (storage.foldername(name))[1] = auth.uid()::text
            OR public.current_user_role() = 'admin'
            OR (
                public.current_user_role() = 'reviewer'
                AND EXISTS (
                    SELECT 1
                    FROM public.escalation_cases ec
                    JOIN public.business_cases bc ON bc.id = ec.case_id
                    WHERE ec.assigned_reviewer_id = auth.uid()
                      AND (
                          bc.owner_user_id::text = (storage.foldername(name))[1]
                          OR bc.id::text = (storage.foldername(name))[1]
                      )
                )
            )
        )
    );
