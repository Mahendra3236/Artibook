from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .models import Comment, PlanStep, Post, Profile, ProfileLink, Project


class SignUpForm(UserCreationForm):
    first_name = forms.CharField(max_length=30)
    last_name = forms.CharField(max_length=30, required=False)
    email = forms.EmailField()

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email"]


SOCIAL_BASE = {   # what a bare username turns into
    "linkedin": "https://www.linkedin.com/in/{}", "github": "https://github.com/{}", "x_twitter": "https://x.com/{}",
    "instagram": "https://www.instagram.com/{}", "facebook": "https://www.facebook.com/{}", "youtube": "https://www.youtube.com/@{}",
}
MAX_PHOTO_MB = 5


def to_url(value, field=None):
    """Accept a full link, a link without https://, or (for social sites) just a username."""
    from django.core.validators import URLValidator
    value = (value or "").strip()
    if not value:
        return ""
    if field in SOCIAL_BASE and "." not in value and "/" not in value:
        import re
        handle = value.lstrip("@")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,60}", handle):
            raise forms.ValidationError("That doesn't look like a valid link or username.")
        value = SOCIAL_BASE[field].format(handle)
    elif not value.lower().startswith(("http://", "https://")):
        value = "https://" + value
    try:
        URLValidator(schemes=["http", "https"])(value)
    except forms.ValidationError:
        raise forms.ValidationError("That doesn't look like a valid link.")
    return value


class ProfileForm(forms.ModelForm):
    remove_photo = forms.BooleanField(required=False, label="Remove my photo")

    class Meta:
        model = Profile
        fields = ["photo", "headline", "bio", "location", "website",
                  "linkedin", "github", "x_twitter", "instagram", "facebook", "youtube", "show_github"]
        widgets = {"bio": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["photo"].widget = forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/gif,image/webp"})
        for name, label in Profile.SOCIALS + [("website", "Website")]:
            f = self.fields[name]
            self.fields[name] = forms.CharField(required=False, label=label, max_length=200, initial=f.initial)
            self.fields[name].widget.attrs["placeholder"] = (
                "https://your-site.com" if name == "website" else f"Link or username, e.g. @yourname")

    def clean(self):
        data = super().clean()
        for name in ["website"] + [n for n, _ in Profile.SOCIALS]:
            try:
                data[name] = to_url(data.get(name), name)
            except forms.ValidationError as e:
                self.add_error(name, e)
        return data

    def clean_photo(self):
        f = self.cleaned_data.get("photo")
        if not f or not hasattr(f, "content_type"):
            return f
        ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
        if ext not in IMAGE_EXT or sniff_media(f) != "image":
            raise forms.ValidationError("Please choose a photo (JPG, PNG, GIF or WebP).")
        if f.size > MAX_PHOTO_MB * 1024 * 1024:
            raise forms.ValidationError(f"That photo is too big. Profile photos can be up to {MAX_PHOTO_MB} MB.")
        return f

    def save(self, commit=True):
        old = Profile.objects.filter(pk=self.instance.pk).values_list("photo", flat=True).first()
        profile = super().save(commit=False)
        if self.cleaned_data.get("remove_photo") and not self.files.get("photo"):
            profile.photo = ""
        if commit:
            profile.save()
            if old and old != profile.photo.name:            # replaced or removed: delete the old file
                profile.photo.storage.delete(old)
        return profile


class ProfileLinkForm(forms.ModelForm):
    class Meta:
        model = ProfileLink
        fields = ["label", "url"]
        labels = {"label": "Name", "url": "Link"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["url"] = forms.CharField(max_length=200, label="Link")
        self.fields["label"].widget.attrs["placeholder"] = "e.g. Portfolio"
        self.fields["url"].widget.attrs["placeholder"] = "https://..."

    def clean_url(self):
        return to_url(self.cleaned_data.get("url"))


ProfileLinkFormSet = forms.inlineformset_factory(
    Profile, ProfileLink, form=ProfileLinkForm, extra=1, max_num=ProfileLink.MAX, validate_max=True, can_delete=True)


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
