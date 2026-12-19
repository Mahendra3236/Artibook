from django.contrib import admin

from .models import ActivityLog, Comment, Friendship, PlanStep, Post, Profile, Project


class PlanStepInline(admin.TabularInline):
    model = PlanStep
    extra = 0


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ["title", "owner", "category", "stage", "visibility", "updated"]
    list_filter = ["category", "stage", "visibility"]
    search_fields = ["title", "summary"]
    inlines = [PlanStepInline]


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    list_display = ["author", "category", "created"]
    list_filter = ["category"]


admin.site.register(Profile)
admin.site.register(Comment)
admin.site.register(Friendship)


admin.site.site_header = "Artibook administration"
admin.site.site_title = "Artibook admin"
admin.site.index_title = "Database"


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    """Read-only: the log is written automatically."""
    list_display = ["created", "kind", "actor_name", "summary"]
    list_filter = ["kind"]
    search_fields = ["actor_name", "summary"]
    readonly_fields = [f.name for f in ActivityLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# ---- Users in the built-in admin: an admin can never delete themselves or the last superuser ----
from django.contrib import messages  # noqa: E402
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402

from .models import last_superuser  # noqa: E402

admin.site.unregister(User)


@admin.register(User)
class SafeUserAdmin(BaseUserAdmin):
    list_display = ["username", "email", "first_name", "is_staff", "is_superuser", "is_active", "date_joined"]

    def has_delete_permission(self, request, obj=None):
        if obj is not None and (obj == request.user or last_superuser(obj)):
            return False
        return super().has_delete_permission(request, obj)

    def delete_queryset(self, request, queryset):
        protected = [u.username for u in queryset if u == request.user or last_superuser(u)]
        if protected:
            messages.error(request, f"Not deleted (you can't delete yourself or the last superuser): {', '.join(protected)}")
        super().delete_queryset(request, queryset.exclude(username__in=protected))
