from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .models import Comment, PlanStep, Post, Profile, Project


class SignUpForm(UserCreationForm):
    first_name = forms.CharField(max_length=30)
    last_name = forms.CharField(max_length=30, required=False)
    email = forms.EmailField()

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email"]


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ["headline", "bio", "location", "website"]
        widgets = {"bio": forms.Textarea(attrs={"rows": 4})}


class ProjectForm(forms.ModelForm):
    class Meta:
        model = Project
        fields = ["title", "summary", "category", "stage", "visibility", "description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 6})}


class PlanStepForm(forms.ModelForm):
    class Meta:
        model = PlanStep
        fields = ["title", "due_date", "notes"]
        widgets = {
            "due_date": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }


IMAGE_EXT = {"jpg", "jpeg", "png", "gif", "webp"}
VIDEO_EXT = {"mp4", "webm", "mov", "m4v"}
MAX_IMAGE_MB = 10
MAX_VIDEO_MB = 100


def sniff_media(f):
    """Look at the first bytes of the file to make sure it really is a photo or video."""
    head = f.read(32)
    f.seek(0)
    if head.startswith(b"\xff\xd8\xff"):
        return "image"                                   # JPEG
    if head.startswith(b"\x89PNG\r\n\x1a\n") or head[:6] in (b"GIF87a", b"GIF89a"):
        return "image"                                   # PNG / GIF
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image"                                   # WebP
    if head[4:8] == b"ftyp":
        return "video"                                   # MP4 / MOV / M4V
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return "video"                                   # WebM
    return None


class PostForm(forms.ModelForm):
    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["body"].required = False
        self.fields["project"].required = False
        self.fields["project"].empty_label = "No linked project"
        self.fields["project"].queryset = (
            Project.objects.filter(owner=user).exclude(visibility=Project.Visibility.PRIVATE)
            if user else Project.objects.none()
        )
        self.fields["media"].widget = forms.ClearableFileInput(
            attrs={"accept": "image/jpeg,image/png,image/gif,image/webp,video/mp4,video/webm,video/quicktime"})

    class Meta:
        model = Post
        fields = ["body", "category", "project", "media"]

    def clean_media(self):
        f = self.cleaned_data.get("media")
        if not f or not hasattr(f, "content_type"):
            return f  # nothing new uploaded
        ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
        kind = sniff_media(f)
        if ext in IMAGE_EXT and kind == "image":
            limit = MAX_IMAGE_MB
        elif ext in VIDEO_EXT and kind == "video":
            limit = MAX_VIDEO_MB
        else:
            raise forms.ValidationError("Please upload a photo (JPG, PNG, GIF, WebP) or a video (MP4, WebM, MOV).")
        if f.size > limit * 1024 * 1024:
            raise forms.ValidationError(f"That file is too big. {kind.title()}s can be up to {limit} MB.")
        self.media_kind = kind
        return f

    def clean(self):
        data = super().clean()
        if not (data.get("body") or "").strip() and not data.get("media"):
            raise forms.ValidationError("Write something or add a photo or video.")
        return data

    def save(self, commit=True):
        post = super().save(commit=False)
        post.media_type = getattr(self, "media_kind", post.media_type if post.media else "")
        if commit:
            post.save()
        return post


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ["body"]
        widgets = {"body": forms.TextInput(attrs={"placeholder": "Write a comment..."})}
        labels = {"body": ""}
